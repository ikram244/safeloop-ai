from odoo import fields, models


class SafeloopAiMessage(models.Model):
    _name = 'safeloop.ai.message'
    _description = 'Message SafeLoop AI'
    _order = 'id'

    conversation_id = fields.Many2one('safeloop.ai.conversation', required=True,
                                      index=True, ondelete='cascade')
    role = fields.Selection(
        [('user', 'Utilisateur'), ('assistant', 'Assistant'), ('error', 'Erreur')],
        required=True)
    content = fields.Text(string='Contenu')
    sources = fields.Json(string='Sources')
    model_name = fields.Char(string='Modèle')
    provider_id = fields.Many2one('safeloop.ai.provider', string="Fournisseur d'IA", ondelete='set null')
    prompt_tokens = fields.Integer()
    completion_tokens = fields.Integer()
    action_ids = fields.One2many('safeloop.ai.action', 'message_id', string='Actions proposées')

    def _to_ui(self):
        self.ensure_one()
        return {
            'id': self.id,
            'role': self.role,
            'content': self.content or '',
            'sources': self.sources or [],
            'actions': self.action_ids._to_ui(),
            'provider': self.provider_id.sudo().name or False,
            'model': self.model_name or False,
            'date': fields.Datetime.to_string(self.create_date),
        }
