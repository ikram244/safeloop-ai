from odoo import fields, models


class SafeloopAiToolLog(models.Model):
    _name = 'safeloop.ai.tool.log'
    _description = "Journal des appels d'outils SafeLoop AI"
    _order = 'id desc'

    conversation_id = fields.Many2one('safeloop.ai.conversation', ondelete='set null', index=True)
    user_id = fields.Many2one('res.users', string='Utilisateur', index=True)
    tool_name = fields.Char(string='Outil', index=True)
    arguments = fields.Text(string='Paramètres')
    success = fields.Boolean(string='Réussi')
    result_summary = fields.Text(string='Résultat (extrait)')
    duration_ms = fields.Integer(string='Durée (ms)')
