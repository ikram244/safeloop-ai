"""Phase 6 : actions assistées.

L'assistant ne modifie jamais les données lui-même : il PROPOSE une action
(enregistrée ici à l'état « proposée »). Elle n'est exécutée que lorsque
l'utilisateur clique sur « Confirmer », avec ses propres droits, et elle est
tracée (journal + message dans l'historique du document créé).

Seules des créations de BROUILLONS sont possibles. Confirmer une commande,
valider une facture, enregistrer un paiement, valider un transfert ou
supprimer un enregistrement ne sont jamais proposés.
"""
import logging

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

ACTION_TYPES = [
    ('sale_quotation', 'Créer un devis (brouillon)'),
    ('purchase_rfq', 'Créer une demande de prix fournisseur (brouillon)'),
    ('activity', 'Planifier une activité'),
]


class SafeloopAiAction(models.Model):
    _name = 'safeloop.ai.action'
    _description = 'Action proposée par SafeLoop AI'
    _order = 'id desc'

    name = fields.Char(string='Action', required=True)
    action_type = fields.Selection(ACTION_TYPES, string='Type', required=True)
    summary = fields.Text(string='Résumé affiché')
    payload = fields.Json(string='Données')
    conversation_id = fields.Many2one('safeloop.ai.conversation', ondelete='cascade', index=True)
    message_id = fields.Many2one('safeloop.ai.message', ondelete='set null', index=True)
    user_id = fields.Many2one('res.users', string='Utilisateur', required=True,
                              default=lambda self: self.env.user, index=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    state = fields.Selection([('proposed', 'Proposée'), ('done', 'Exécutée'), ('refused', 'Refusée'),
                              ('failed', 'Échec')], default='proposed', string='État', required=True)
    result_model = fields.Char(readonly=True)
    result_id = fields.Integer(readonly=True)
    result_name = fields.Char(string='Résultat', readonly=True)
    error_message = fields.Text(readonly=True)
    executed_at = fields.Datetime(readonly=True)

    def _to_ui(self):
        return [{
            'id': a.id, 'name': a.name, 'summary': a.summary or '', 'state': a.state,
            'result_model': a.result_model or False, 'result_id': a.result_id or False,
            'result_name': a.result_name or False, 'error': a.error_message or False,
        } for a in self]

    # ------------------------------------------------------------------
    def action_confirm(self):
        """Exécute l'action, avec les droits de l'utilisateur qui confirme."""
        self.ensure_one()
        if self.user_id != self.env.user:
            raise UserError(_("Seul l'utilisateur à qui l'action a été proposée peut la confirmer."))
        if self.state != 'proposed':
            raise UserError(_('Cette action a déjà été traitée.'))
        executor = getattr(self, f'_execute_{self.action_type}')
        try:
            with self.env.cr.savepoint():
                record = executor(self.payload or {})
                record.message_post(body=Markup('<p>%s</p>') % escape(
                    _('Créé avec SafeLoop AI à la demande de %s.', self.env.user.name)))
        except Exception as exc:  # noqa: BLE001 - l'échec est montré à l'utilisateur
            _logger.info('SafeLoop AI: action %s en échec: %s', self.id, exc)
            self.write({'state': 'failed', 'error_message': str(exc)[:1000]})
            return self._to_ui()[0]
        self.write({
            'state': 'done', 'executed_at': fields.Datetime.now(),
            'result_model': record._name, 'result_id': record.id, 'result_name': record.display_name,
        })
        return self._to_ui()[0]

    def action_refuse(self):
        self.ensure_one()
        if self.user_id != self.env.user or self.state != 'proposed':
            raise UserError(_('Cette action ne peut plus être refusée.'))
        self.state = 'refused'
        return self._to_ui()[0]

    def action_open_result(self):
        self.ensure_one()
        if not self.result_model:
            return False
        return {'type': 'ir.actions.act_window', 'res_model': self.result_model, 'res_id': self.result_id,
                'views': [(False, 'form')], 'target': 'current'}

    # ------------------------------------------------------------------
    # Exécuteurs (création de brouillons uniquement)
    # ------------------------------------------------------------------
    def _execute_sale_quotation(self, data):
        lines = [(0, 0, {'product_id': l['product_id'], 'product_uom_qty': l['quantity'],
                         **({'price_unit': l['price_unit']} if l.get('price_unit') is not None else {})})
                 for l in data.get('lines', [])]
        vals = {'partner_id': data['partner_id'], 'order_line': lines}
        if data.get('note'):
            vals['note'] = data['note']
        return self.env['sale.order'].create(vals)

    def _execute_purchase_rfq(self, data):
        lines = [(0, 0, {'product_id': l['product_id'], 'product_qty': l['quantity'],
                         **({'price_unit': l['price_unit']} if l.get('price_unit') is not None else {})})
                 for l in data.get('lines', [])]
        vals = {'partner_id': data['partner_id'], 'order_line': lines}
        if data.get('note'):
            vals['note'] = data['note']
        return self.env['purchase.order'].create(vals)

    def _execute_activity(self, data):
        record = self.env[data['res_model']].browse(data['res_id']).exists()
        if not record:
            raise UserError(_('Le document ciblé n\'existe plus.'))
        record.check_access('write')
        record.activity_schedule(
            'mail.mail_activity_data_todo',
            date_deadline=fields.Date.to_date(data.get('date_deadline')) or fields.Date.context_today(self),
            summary=(data.get('summary') or '')[:100],
            note=escape(data.get('note') or ''),
            user_id=data.get('user_id') or self.env.uid,
        )
        return record

    @api.model
    def propose(self, action_type, name, summary, payload):
        conversation_id = self.env.context.get('safeloop_conversation_id')
        return self.create({
            'action_type': action_type, 'name': name, 'summary': summary,
            'payload': payload, 'conversation_id': conversation_id,
        })
