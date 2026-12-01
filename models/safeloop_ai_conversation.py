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
        return [{'id': c.id, 'name': c.name,
                 'last_message_date': fields.Datetime.to_string(c.last_message_date)}
                for c in convs]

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

    def ask(self, content, page_context=None):
        """Enregistre la question de l'utilisateur, obtient la réponse de
        l'assistant et renvoie les deux messages pour l'interface."""
        self.ensure_one()
        content = (content or '').strip()
        if not content:
            raise UserError(_('Le message est vide.'))
        if len(content) > 8000:
            raise UserError(_('Le message est trop long (8000 caractères au maximum).'))

        provider = self.env['safeloop.ai.provider']._get_active_provider()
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
            'conversation': {'id': self.id, 'name': self.name},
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
