import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..services.llm_client import LLMError
from ..services.orchestrator import Orchestrator

_logger = logging.getLogger(__name__)


class SafeloopAiConversation(models.Model):
    _name = 'safeloop.ai.conversation'
    _description = 'Conversation SafeLoop AI'
    _order = 'last_message_date desc, id desc'

    name = fields.Char(string='Titre', required=True, default=lambda self: _('Nouvelle conversation'))
    user_id = fields.Many2one('res.users', string='Utilisateur', required=True, index=True,
                              default=lambda self: self.env.user, ondelete='cascade')
    company_id = fields.Many2one('res.company', string='Société',
                                 default=lambda self: self.env.company)
    message_ids = fields.One2many('safeloop.ai.message', 'conversation_id', string='Messages')
    message_count = fields.Integer(compute='_compute_message_count', string='Nombre de messages')
    last_message_date = fields.Datetime(string='Dernier message', default=fields.Datetime.now, index=True)
    active = fields.Boolean(default=True)
    provider_id = fields.Many2one('safeloop.ai.provider', string="Fournisseur d'IA", ondelete='set null',
                                  help="Fournisseur choisi pour cette conversation (sinon celui par défaut).")

    @api.depends('message_ids')
    def _compute_message_count(self):
        for conv in self:
            conv.message_count = len(conv.message_ids)

    # ------------------------------------------------------------------
    # API appelée par l'interface
    # ------------------------------------------------------------------
    @api.model
    def get_conversations(self, limit=50):
        convs = self.search([('user_id', '=', self.env.uid)], limit=limit)
        return [{'id': c.id, 'name': c.name, 'provider_id': c.provider_id.id or False,
                 'last_message_date': fields.Datetime.to_string(c.last_message_date)}
                for c in convs]

    @api.model
    def get_providers(self):
        """Fournisseurs actifs proposés dans le sélecteur (la clé n'est jamais renvoyée)."""
        Provider = self.env['safeloop.ai.provider']
        providers = Provider.search([])
        default = providers[:1]
        return {
            'default_id': default.id or False,
            'providers': [{
                'id': p.id, 'name': p.name, 'model_name': p.model_name,
                'ready': bool(p.has_api_key or p.provider_type == 'ollama'),
            } for p in providers],
        }

    def get_messages(self):
        self.ensure_one()
        return [m._to_ui() for m in self.message_ids.sorted('id')]

    @api.model
    def create_conversation(self):
        return self.create({}).id

    def rename(self, name):
        self.ensure_one()
        name = (name or '').strip()
        if name:
            self.name = name[:120]
        return True

    def archive_conversation(self):
        self.write({'active': False})
        return True

    def ask(self, content, page_context=None, provider_id=None):
        """Enregistre la question de l'utilisateur, obtient la réponse de
        l'assistant et renvoie les deux messages pour l'interface."""
        self.ensure_one()
        content = (content or '').strip()
        if not content:
            raise UserError(_('Le message est vide.'))
        if len(content) > 8000:
            raise UserError(_('Le message est trop long (8000 caractères au maximum).'))

        Provider = self.env['safeloop.ai.provider']
        provider = Provider.browse()
        if provider_id:
            provider = Provider.search([('id', '=', int(provider_id))], limit=1)
            if not provider:
                raise UserError(_("Le fournisseur d'IA choisi n'existe plus ou a été désactivé."))
            if not provider.has_api_key and provider.provider_type != 'ollama':
                raise UserError(_("Le fournisseur « %s » n'a pas de clé d'API. Choisissez-en un autre.", provider.name))
            if self.provider_id != provider:
                self.provider_id = provider
        elif self.provider_id and self.provider_id.active:
            provider = self.provider_id
        if not provider:
            provider = Provider._get_active_provider()
        self._check_rate_limit(provider)

        Message = self.env['safeloop.ai.message']
        user_msg = Message.create({'conversation_id': self.id, 'role': 'user', 'content': content})
        if len(self.message_ids.filtered(lambda m: m.role == 'user')) == 1:
            self.name = content[:60] + ('…' if len(content) > 60 else '')

        try:
            result = Orchestrator(self.env, provider).run(self, page_context=page_context)
            answer = Message.create({
                'conversation_id': self.id,
                'role': 'assistant',
                'content': result['content'] or _("Je n'ai pas de réponse à proposer."),
                'sources': result['sources'],
                'model_name': result['model'],
                'provider_id': provider.id,
                'prompt_tokens': result['usage'].get('prompt_tokens', 0),
                'completion_tokens': result['usage'].get('completion_tokens', 0),
            })
        except LLMError as exc:
            answer = Message.create({'conversation_id': self.id, 'role': 'error', 'content': str(exc)})

        # Actions proposées pendant cette réponse : affichées sous le message, à confirmer.
        self.env['safeloop.ai.action'].search([
            ('conversation_id', '=', self.id), ('message_id', '=', False), ('state', '=', 'proposed'),
        ]).write({'message_id': answer.id})

        self.last_message_date = fields.Datetime.now()
        return {
            'conversation': {'id': self.id, 'name': self.name, 'provider_id': self.provider_id.id or False},
            'messages': [user_msg._to_ui(), answer._to_ui()],
        }

    def _check_rate_limit(self, provider):
        limit = provider.sudo().rate_limit_per_hour
        if limit <= 0:
            return
        since = fields.Datetime.now() - timedelta(hours=1)
        count = self.env['safeloop.ai.message'].search_count([
            ('conversation_id.user_id', '=', self.env.uid),
            ('role', '=', 'user'),
            ('create_date', '>=', since),
        ])
        if count >= limit:
            raise UserError(_('Vous avez atteint la limite de %s questions par heure. '
                              'Réessayez un peu plus tard.', limit))
