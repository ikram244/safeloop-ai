from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..services.llm_client import LLMClient, LLMError

PROVIDER_URLS = {
    'groq': 'https://api.groq.com/openai/v1',
    'openai': 'https://api.openai.com/v1',
    'mistral': 'https://api.mistral.ai/v1',
    'ollama': 'http://localhost:11434/v1',
}


class SafeloopAiProvider(models.Model):
    _name = 'safeloop.ai.provider'
    _description = "Fournisseur d'IA SafeLoop"
    _order = 'sequence, id'

    name = fields.Char(string='Nom', required=True)
    sequence = fields.Integer(default=10, help="Le premier fournisseur actif est utilisé.")
    active = fields.Boolean(default=True)
    provider_type = fields.Selection(
        [('groq', 'Groq'), ('openai', 'OpenAI'), ('mistral', 'Mistral'),
         ('ollama', 'Ollama (local)'), ('custom', 'Autre (compatible OpenAI)')],
        string='Type', required=True, default='groq')
    base_url = fields.Char(string="Adresse de l'API", required=True,
                           default=PROVIDER_URLS['groq'])
    model_name = fields.Char(string='Modèle', required=True,
                             help="Identifiant exact du modèle, par ex. un modèle Llama de Groq "
                                  "capable d'appeler des outils. Bouton « Lister les modèles » pour voir ceux disponibles.")
    api_key = fields.Char(string="Clé d'API", groups='safeloop_ai.group_safeloop_ai_admin',
                          help="Stockée sur le serveur, jamais envoyée au navigateur des utilisateurs.")
    has_api_key = fields.Boolean(compute='_compute_has_api_key', string='Clé renseignée')
    temperature = fields.Float(default=0.2)
    max_tokens = fields.Integer(string='Jetons max. par réponse', default=1500)
    timeout = fields.Integer(string='Délai max. (s)', default=60)
    max_tool_steps = fields.Integer(string="Étapes d'outils max.", default=5)
    rate_limit_per_hour = fields.Integer(string='Questions max. par heure et par utilisateur', default=30)
    available_models = fields.Text(string='Modèles disponibles', readonly=True)

    @api.depends_context('uid')
    def _compute_has_api_key(self):
        for provider in self:
            provider.has_api_key = bool(provider.sudo().api_key)

    @api.onchange('provider_type')
    def _onchange_provider_type(self):
        if self.provider_type in PROVIDER_URLS:
            self.base_url = PROVIDER_URLS[self.provider_type]

    @api.model
    def _get_active_provider(self):
        provider = self.search([], limit=1)
        if not provider:
            raise UserError(_("Aucun fournisseur d'IA n'est configuré. "
                              "Un administrateur doit le faire dans SafeLoop AI > Configuration."))
        if not provider.has_api_key and provider.provider_type != 'ollama':
            raise UserError(_("La clé d'API du fournisseur d'IA n'est pas renseignée. "
                              "Un administrateur doit la saisir dans SafeLoop AI > Configuration."))
        return provider

    def _client(self):
        self.ensure_one()
        p = self.sudo()
        return LLMClient(p.base_url, p.api_key, p.model_name, timeout=p.timeout,
                         temperature=p.temperature, max_tokens=p.max_tokens)

    def action_test_connection(self):
        self.ensure_one()
        try:
            response = self._client().chat(
                [{'role': 'user', 'content': 'Réponds seulement : OK'}])
        except LLMError as exc:
            raise UserError(str(exc))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'title': _('Connexion réussie'),
                'message': _('Modèle %(model)s, réponse en %(ms)s ms : %(text)s',
                             model=response.model, ms=response.duration_ms,
                             text=(response.content or '')[:80]),
                'sticky': False,
            },
        }

    def action_list_models(self):
        self.ensure_one()
        try:
            names = self._client().list_models()
        except LLMError as exc:
            raise UserError(str(exc))
        self.available_models = '\n'.join(names) or _('Aucun modèle renvoyé.')
        return True
