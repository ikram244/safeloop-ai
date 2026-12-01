"""Phase 5 : alertes et surveillance.

Les règles sont évaluées par une tâche planifiée (toutes les heures). La
détection est un calcul exact ; chaque destinataire ne reçoit que les alertes
sur des documents qu'il a le droit de lire (vérifié avec ses propres droits).
"""
import logging
from datetime import timedelta

from markupsafe import Markup, escape

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

ALERT_TYPES = [
    ('stock_low', 'Stock sous le seuil de réapprovisionnement'),
    ('sale_undelivered', 'Commande client non livrée'),
    ('invoice_overdue', 'Facture client échue et impayée'),
    ('quote_stale', 'Devis sans réponse'),
    ('purchase_late', 'Réception fournisseur en retard'),
]
REQUIRED_MODEL = {
    'stock_low': 'stock.warehouse.orderpoint',
    'sale_undelivered': 'sale.order',
    'invoice_overdue': 'account.move',
    'quote_stale': 'sale.order',
    'purchase_late': 'purchase.order',
}


class SafeloopAiAlertRule(models.Model):
    _name = 'safeloop.ai.alert.rule'
    _description = "Règle d'alerte SafeLoop AI"
    _order = 'sequence, id'

    name = fields.Char(string='Nom', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    alert_type = fields.Selection(ALERT_TYPES, string='Condition', required=True)
    threshold_days = fields.Integer(string='Délai (jours)', default=7,
                                    help="Nombre de jours avant de déclencher l'alerte (sans effet pour le stock).")
    company_ids = fields.Many2many('res.company', string='Sociétés',
                                   help='Laisser vide pour toutes les sociétés.')
    recipient_user_ids = fields.Many2many('res.users', 'safeloop_ai_alert_rule_user_rel',
                                          'rule_id', 'user_id', string='Destinataires')
    recipient_group_ids = fields.Many2many('res.groups', 'safeloop_ai_alert_rule_group_rel',
                                           'rule_id', 'group_id', string='Groupes destinataires')
    notify_by_activity = fields.Boolean(string="Créer une activité sur le document", default=True)
    last_run = fields.Datetime(string='Dernière vérification', readonly=True)
    alert_ids = fields.One2many('safeloop.ai.alert', 'rule_id', string='Alertes')
    open_alert_count = fields.Integer(compute='_compute_open_alert_count', string='Alertes ouvertes')
    is_available = fields.Boolean(compute='_compute_is_available', string='Application installée')

    def _compute_open_alert_count(self):
        data = self.env['safeloop.ai.alert']._read_group(
            [('rule_id', 'in', self.ids), ('state', '=', 'open')], ['rule_id'], ['__count'])
        counts = {rule.id: count for rule, count in data}
        for rule in self:
            rule.open_alert_count = counts.get(rule.id, 0)

    def _compute_is_available(self):
        for rule in self:
            rule.is_available = REQUIRED_MODEL.get(rule.alert_type) in self.env

    # ------------------------------------------------------------------
    def _recipients(self):
        self.ensure_one()
        group_users = (self.recipient_group_ids.all_user_ids
                       if 'all_user_ids' in self.env['res.groups']._fields
                       else self.recipient_group_ids.user_ids)
        users = self.recipient_user_ids | group_users
        return users.filtered(lambda u: u.active and not u.share)

    def _company_domain(self, field='company_id'):
        return [(field, 'in', self.company_ids.ids)] if self.company_ids else []

    def _candidates(self):
        """Renvoie une liste de (enregistrement, titre, message) pour la règle.
        Évalué en superutilisateur ; le filtrage par destinataire vient après."""
        self.ensure_one()
        env = self.env
        model = REQUIRED_MODEL.get(self.alert_type)
        if model not in env:
            return []
        today = fields.Date.context_today(self)
        limit_dt = fields.Datetime.now() - timedelta(days=self.threshold_days or 0)
        out = []
        if self.alert_type == 'stock_low':
            for op in env['stock.warehouse.orderpoint'].sudo().search(self._company_domain(), limit=2000):
                if op.qty_forecast < op.product_min_qty:
                    out.append((op.product_id.product_tmpl_id,
                                _('Stock bas : %s', op.product_id.display_name),
                                _('%(product)s à %(wh)s : stock prévu %(qty)s, minimum %(min)s.',
                                  product=op.product_id.display_name, wh=op.warehouse_id.name,
                                  qty=round(op.qty_forecast, 2), min=op.product_min_qty)))
        elif self.alert_type == 'sale_undelivered':
            SO = env['sale.order'].sudo()
            if 'delivery_status' in SO._fields:
                for so in SO.search([('state', '=', 'sale'), ('date_order', '<', limit_dt),
                                     ('delivery_status', 'in', ('pending', 'started', 'partial'))]
                                    + self._company_domain(), limit=500):
                    out.append((so, _('Commande non livrée : %s', so.name),
                                _('%(name)s (%(partner)s), confirmée le %(date)s, n\'est pas entièrement livrée.',
                                  name=so.name, partner=so.partner_id.display_name, date=so.date_order.date())))
        elif self.alert_type == 'invoice_overdue':
            for inv in env['account.move'].sudo().search(
                    [('move_type', '=', 'out_invoice'), ('state', '=', 'posted'),
                     ('payment_state', 'in', ('not_paid', 'partial')),
                     ('invoice_date_due', '<', today - timedelta(days=self.threshold_days or 0))]
                    + self._company_domain(), limit=500):
                out.append((inv, _('Facture impayée : %s', inv.name),
                            _('%(name)s (%(partner)s) : %(amount)s %(cur)s restant, échéance %(due)s.',
                              name=inv.name, partner=inv.partner_id.display_name,
                              amount=round(inv.amount_residual, 2), cur=inv.currency_id.name,
                              due=inv.invoice_date_due)))
        elif self.alert_type == 'quote_stale':
            for so in env['sale.order'].sudo().search(
                    [('state', '=', 'sent'), ('write_date', '<', limit_dt)] + self._company_domain(), limit=500):
                out.append((so, _('Devis sans réponse : %s', so.name),
                            _('Le devis %(name)s envoyé à %(partner)s n\'a pas évolué depuis plus de %(days)s jours.',
                              name=so.name, partner=so.partner_id.display_name, days=self.threshold_days)))
        elif self.alert_type == 'purchase_late':
            PO = env['purchase.order'].sudo()
            if 'receipt_status' in PO._fields:
                for po in PO.search([('state', '=', 'purchase'), ('receipt_status', 'in', ('pending', 'partial')),
                                     ('date_planned', '<', limit_dt)] + self._company_domain(), limit=500):
                    out.append((po, _('Réception en retard : %s', po.name),
                                _('%(name)s (%(partner)s) devait être reçue le %(date)s.',
                                  name=po.name, partner=po.partner_id.display_name, date=po.date_planned.date())))
        return out

    def action_run(self):
        Alert = self.env['safeloop.ai.alert'].sudo()
        for rule in self:
            try:
                candidates = rule._candidates()
            except Exception:  # noqa: BLE001 - une règle en erreur ne bloque pas les autres
                _logger.exception('SafeLoop AI: règle d\'alerte %s en erreur', rule.name)
                continue
            seen_keys = set()
            recipients = rule._recipients()
            for record, title, message in candidates:
                for user in recipients:
                    # Le destinataire doit pouvoir lire le document avec ses propres droits.
                    readable = record.with_user(user).with_context(
                        allowed_company_ids=user.company_ids.ids)._filtered_access('read')
                    if not readable:
                        continue
                    key = f'{rule.id}:{record._name}:{record.id}:{user.id}'
                    seen_keys.add(key)
                    if Alert.search_count([('key', '=', key), ('state', '=', 'open')]):
                        continue
                    alert = Alert.create({
                        'rule_id': rule.id, 'key': key, 'name': title, 'message': message,
                        'res_model': record._name, 'res_id': record.id, 'user_id': user.id,
                        'company_id': record.company_id.id if 'company_id' in record._fields else False,
                    })
                    alert._notify(rule.notify_by_activity)
            # Les alertes dont la condition a disparu sont closes automatiquement.
            Alert.search([('rule_id', '=', rule.id), ('state', '=', 'open'),
                          ('key', 'not in', list(seen_keys))]).write({'state': 'resolved'})
            rule.last_run = fields.Datetime.now()
        return True

    @api.model
    def _cron_run_all(self):
        self.search([]).action_run()


class SafeloopAiAlert(models.Model):
    _name = 'safeloop.ai.alert'
    _description = 'Alerte SafeLoop AI'
    _order = 'create_date desc, id desc'

    name = fields.Char(string='Alerte', required=True)
    message = fields.Text(string='Détail')
    rule_id = fields.Many2one('safeloop.ai.alert.rule', string='Règle', ondelete='cascade', index=True)
    alert_type = fields.Selection(related='rule_id.alert_type', store=True, string='Condition')
    key = fields.Char(index=True, readonly=True)
    res_model = fields.Char(string='Modèle', readonly=True)
    res_id = fields.Integer(string='Identifiant', readonly=True)
    user_id = fields.Many2one('res.users', string='Destinataire', index=True, required=True)
    company_id = fields.Many2one('res.company', string='Société')
    state = fields.Selection([('open', 'À traiter'), ('done', 'Traitée'), ('resolved', 'Résolue automatiquement')],
                             string='État', default='open', index=True)

    def _notify(self, with_activity=True):
        for alert in self:
            record = self.env[alert.res_model].sudo().browse(alert.res_id).exists()
            if with_activity and record and hasattr(record, 'activity_schedule'):
                try:
                    record.activity_schedule(
                        'mail.mail_activity_data_todo',
                        date_deadline=fields.Date.context_today(alert),
                        summary=alert.name[:100],
                        note=Markup('<p>%s</p><p><i>%s</i></p>') % (
                            escape(alert.message or ''), escape(_('Alerte SafeLoop AI'))),
                        user_id=alert.user_id.id,
                    )
                except Exception:  # noqa: BLE001
                    _logger.info('SafeLoop AI: activité impossible sur %s,%s', alert.res_model, alert.res_id)

    def action_open_record(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'res_id': self.res_id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
        }

    def action_done(self):
        self.write({'state': 'done'})
        return True
