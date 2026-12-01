"""Phase 2 : outils de lecture des données de l'ERP.

Tous les outils travaillent avec l'utilisateur courant (aucun sudo) : les
droits, règles d'enregistrement et sociétés autorisées s'appliquent.
"""
import re

from odoo import fields

from .tool_registry import tool
from .tools_common import (
    PERIOD_PARAMS, dt_bounds, find_partner, find_product, money, resolve_period,
    selection_label,
)

SALE_STATES_CONFIRMED = ('sale',)


def _period_info(start, end):
    return {'du': str(start), 'au': str(end)}


def _limit(value, default, maximum):
    try:
        return max(1, min(int(value or default), maximum))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Ventes
# ---------------------------------------------------------------------------
@tool(
    name='ventes_chiffre_affaires',
    description=(
        "Chiffre d'affaires des commandes clients confirmées (hors taxes) sur une période, "
        "avec un détail optionnel par mois, par commercial, par client ou par société."
    ),
    parameters={'type': 'object', 'properties': {
        **PERIOD_PARAMS,
        'detail': {'type': 'string', 'enum': ['aucun', 'mois', 'commercial', 'client', 'societe'],
                   'description': 'Ventilation souhaitée'},
    }},
    models=('sale.order',), domain='ventes',
)
def ventes_chiffre_affaires(env, periode=None, date_debut=None, date_fin=None, detail='aucun'):
    start, end = resolve_period(env, periode, date_debut, date_fin)
    d0, d1 = dt_bounds(start, end)
    domain = [('state', 'in', SALE_STATES_CONFIRMED), ('date_order', '>=', d0), ('date_order', '<=', d1)]
    SO = env['sale.order']
    totals = SO._read_group(domain, ['currency_id'], ['amount_untaxed:sum', '__count'])
    result = {
        'periode': _period_info(start, end),
        'total_hors_taxes': [money(amount, cur) for cur, amount, _count in totals] or ['0'],
        'nombre_commandes': sum(c for _cur, _a, c in totals),
    }
    group_field = {'mois': 'date_order:month', 'commercial': 'user_id',
                   'client': 'partner_id', 'societe': 'company_id'}.get(detail)
    if group_field:
        rows = SO._read_group(domain, [group_field, 'currency_id'], ['amount_untaxed:sum', '__count'],
                              order='amount_untaxed:sum desc', limit=30)
        result['detail'] = [{
            'groupe': (key.strftime('%Y-%m') if hasattr(key, 'strftime')
                       else (key.display_name if key else 'Non défini')),
            'montant': money(amount, cur), 'commandes': count,
        } for key, cur, amount, count in rows]
    return result


@tool(
    name='meilleurs_produits',
    description="Produits les plus vendus sur une période (commandes confirmées), par montant ou par quantité.",
    parameters={'type': 'object', 'properties': {
        **PERIOD_PARAMS,
        'critere': {'type': 'string', 'enum': ['montant', 'quantite']},
        'limite': {'type': 'integer', 'description': 'Nombre de produits (10 par défaut)'},
    }},
    models=('sale.order.line',), domain='ventes',
)
def meilleurs_produits(env, periode=None, date_debut=None, date_fin=None, critere='montant', limite=10):
    start, end = resolve_period(env, periode, date_debut, date_fin)
    d0, d1 = dt_bounds(start, end)
    domain = [('order_id.state', 'in', SALE_STATES_CONFIRMED), ('order_id.date_order', '>=', d0),
              ('order_id.date_order', '<=', d1), ('product_id', '!=', False), ('display_type', '=', False)]
    order = 'price_subtotal:sum desc' if critere != 'quantite' else 'product_uom_qty:sum desc'
    rows = env['sale.order.line']._read_group(
        domain, ['product_id'], ['product_uom_qty:sum', 'price_subtotal:sum'],
        order=order, limit=_limit(limite, 10, 50))
    currency = env.company.currency_id
    return {
        'periode': _period_info(start, end),
        'produits': [{'produit': p.display_name, 'quantite': round(q, 2),
                      'montant_hors_taxes': money(a, currency)} for p, q, a in rows],
        'remarque': ("Montants additionnés dans la devise de chaque commande." if rows
                     else "Aucune vente confirmée sur la période."),
    }


@tool(
    name='meilleurs_clients',
    description="Clients ayant le plus commandé sur une période (commandes confirmées, hors taxes).",
    parameters={'type': 'object', 'properties': {
        **PERIOD_PARAMS, 'limite': {'type': 'integer'}}},
    models=('sale.order',), domain='ventes',
)
def meilleurs_clients(env, periode=None, date_debut=None, date_fin=None, limite=10):
    start, end = resolve_period(env, periode, date_debut, date_fin)
    d0, d1 = dt_bounds(start, end)
    rows = env['sale.order']._read_group(
        [('state', 'in', SALE_STATES_CONFIRMED), ('date_order', '>=', d0), ('date_order', '<=', d1)],
        ['partner_id', 'currency_id'], ['amount_untaxed:sum', '__count'],
        order='amount_untaxed:sum desc', limit=_limit(limite, 10, 50))
    return {'periode': _period_info(start, end),
            'clients': [{'client': p.display_name, 'montant': money(a, c), 'commandes': n}
                        for p, c, a, n in rows]}


@tool(
    name='commandes_clients_en_attente',
    description=(
        "Devis non confirmés, commandes confirmées pas encore livrées ou pas encore facturées. "
        "type : 'devis', 'a_livrer', 'a_facturer' ou 'tous'."
    ),
    parameters={'type': 'object', 'properties': {
        'type': {'type': 'string', 'enum': ['devis', 'a_livrer', 'a_facturer', 'tous']},
        'client': {'type': 'string', 'description': 'Nom du client (optionnel)'},
        'limite': {'type': 'integer'}}},
    models=('sale.order',), domain='ventes',
)
def commandes_clients_en_attente(env, type='tous', client=None, limite=20):
    SO = env['sale.order']
    domains = {
        'devis': [('state', 'in', ('draft', 'sent'))],
        'a_facturer': [('state', '=', 'sale'), ('invoice_status', '=', 'to invoice')],
    }
    if 'delivery_status' in SO._fields:
        domains['a_livrer'] = [('state', '=', 'sale'),
                               ('delivery_status', 'in', ('pending', 'started', 'partial'))]
    selected = list(domains) if type in (None, 'tous') else [type]
    partners = find_partner(env, client, limit=20) if client else None
    out = {}
    for key in selected:
        if key not in domains:
            out[key] = "Non disponible (application Inventaire non installée)."
            continue
        domain = list(domains[key])
        if partners is not None:
            domain.append(('partner_id', 'child_of', partners.ids))
        orders = SO.search(domain, order='date_order asc', limit=_limit(limite, 20, 50))
        out[key] = {
            'nombre_total': SO.search_count(domain),
            'commandes': [{
                'reference': o.name, 'client': o.partner_id.display_name,
                'date': str(o.date_order.date()) if o.date_order else None,
                'montant': money(o.amount_total, o.currency_id),
                'etat': selection_label(o, 'state'), 'societe': o.company_id.name,
            } for o in orders],
        }
    return out


# ---------------------------------------------------------------------------
# Factures
# ---------------------------------------------------------------------------
@tool(
    name='facturation_chiffre_affaires',
    description=("Chiffre d'affaires facturé (factures clients validées moins avoirs, hors taxes) "
                 "sur une période, par société."),
    parameters={'type': 'object', 'properties': {**PERIOD_PARAMS}},
    models=('account.move',), domain='factures',
)
def facturation_chiffre_affaires(env, periode=None, date_debut=None, date_fin=None):
    start, end = resolve_period(env, periode, date_debut, date_fin)
    rows = env['account.move']._read_group(
        [('move_type', 'in', ('out_invoice', 'out_refund')), ('state', '=', 'posted'),
         ('invoice_date', '>=', start), ('invoice_date', '<=', end)],
        ['company_id'], ['amount_untaxed_signed:sum', '__count'])
    return {'periode': _period_info(start, end),
            'par_societe': [{'societe': c.name, 'montant_hors_taxes': money(a, c.currency_id),
                             'nombre_factures': n} for c, a, n in rows]}


def _unpaid(env, move_types, partner=None, overdue_only=False, limit=30):
    Move = env['account.move']
    today = fields.Date.context_today(env.user)
    domain = [('move_type', 'in', move_types), ('state', '=', 'posted'),
              ('payment_state', 'in', ('not_paid', 'partial'))]
    if overdue_only:
        domain.append(('invoice_date_due', '<', today))
    if partner:
        partners = find_partner(env, partner, limit=20)
        domain.append(('partner_id', 'child_of', partners.ids))
    by_partner = Move._read_group(domain, ['partner_id', 'company_id'],
                                  ['amount_residual_signed:sum', '__count'],
                                  order='amount_residual_signed:sum desc', limit=limit)
    moves = Move.search(domain, order='invoice_date_due asc', limit=limit)
    return {
        'par_partenaire': [{'partenaire': p.display_name, 'societe': c.name,
                            'reste_a_payer': money(abs(a), c.currency_id), 'factures': n}
                           for p, c, a, n in by_partner],
        'factures': [{
            'numero': m.name, 'partenaire': m.partner_id.display_name,
            'echeance': str(m.invoice_date_due) if m.invoice_date_due else None,
            'jours_de_retard': ((today - m.invoice_date_due).days
                                if m.invoice_date_due and m.invoice_date_due < today else 0),
            'reste_a_payer': money(m.amount_residual, m.currency_id),
            'statut_paiement': selection_label(m, 'payment_state'),
            'societe': m.company_id.name,
        } for m in moves],
        'nombre_total': Move.search_count(domain),
    }


@tool(
    name='factures_clients_impayees',
    description="Factures clients validées non payées ou partiellement payées, regroupées par client, avec les retards.",
    parameters={'type': 'object', 'properties': {
        'client': {'type': 'string'},
        'en_retard_seulement': {'type': 'boolean'},
        'limite': {'type': 'integer'}}},
    models=('account.move',), domain='factures',
)
def factures_clients_impayees(env, client=None, en_retard_seulement=False, limite=30):
    return _unpaid(env, ('out_invoice',), client, en_retard_seulement, _limit(limite, 30, 50))


@tool(
    name='factures_fournisseurs_a_payer',
    description="Factures fournisseurs validées restant à payer, regroupées par fournisseur.",
    parameters={'type': 'object', 'properties': {
        'fournisseur': {'type': 'string'},
        'en_retard_seulement': {'type': 'boolean'},
        'limite': {'type': 'integer'}}},
    models=('account.move',), domain='factures',
)
def factures_fournisseurs_a_payer(env, fournisseur=None, en_retard_seulement=False, limite=30):
    return _unpaid(env, ('in_invoice',), fournisseur, en_retard_seulement, _limit(limite, 30, 50))


# ---------------------------------------------------------------------------
# Stock
# ---------------------------------------------------------------------------
def _warehouses(env, name):
    Warehouse = env['stock.warehouse']
    if not name:
        return Warehouse
    return Warehouse.search(['|', ('name', 'ilike', name), ('code', '=ilike', name)])


@tool(
    name='stock_faible',
    description=(
        "Produits sous leur seuil minimum de réapprovisionnement et produits stockables en rupture "
        "(quantité disponible nulle ou négative), éventuellement pour un entrepôt (nom ou code)."
    ),
    parameters={'type': 'object', 'properties': {
        'entrepot': {'type': 'string', 'description': "Nom ou code d'entrepôt, ex. TNG"},
        'limite': {'type': 'integer'}}},
    models=('stock.warehouse.orderpoint', 'stock.quant'), domain='stock',
)
def stock_faible(env, entrepot=None, limite=30):
    limit = _limit(limite, 30, 60)
    warehouses = _warehouses(env, entrepot)
    if entrepot and not warehouses:
        return {'erreur': f"Aucun entrepôt trouvé pour « {entrepot} »."}
    op_domain = []
    if warehouses:
        op_domain.append(('warehouse_id', 'in', warehouses.ids))
    below = []
    for op in env['stock.warehouse.orderpoint'].search(op_domain, limit=500):
        if op.qty_forecast < op.product_min_qty:
            below.append({
                'produit': op.product_id.display_name, 'entrepot': op.warehouse_id.name,
                'societe': op.company_id.name,
                'stock_prevu': round(op.qty_forecast, 2), 'en_stock': round(op.qty_on_hand, 2),
                'minimum': op.product_min_qty, 'maximum': op.product_max_qty,
            })
    Product = env['product.product']
    ruptures = []
    scopes = [(wh.name, {'warehouse_id': wh.id}) for wh in warehouses] or \
        [('toutes les sociétés autorisées', {})]
    for label, ctx in scopes:
        for p in Product.with_context(**ctx).search([('is_storable', '=', True)], limit=2000):
            if p.qty_available <= 0:
                ruptures.append({'produit': p.display_name, 'portee': label,
                                 'disponible': round(p.qty_available, 2),
                                 'prevu': round(p.virtual_available, 2)})
    return {'sous_le_minimum': below[:limit], 'nombre_sous_le_minimum': len(below),
            'en_rupture': ruptures[:limit], 'nombre_en_rupture': len(ruptures)}


@tool(
    name='stock_produit',
    description="Quantités en stock d'un produit (nom ou référence), par entrepôt et par emplacement interne.",
    parameters={'type': 'object', 'properties': {
        'produit': {'type': 'string'}}, 'required': ['produit']},
    models=('stock.quant',), domain='stock',
)
def stock_produit(env, produit):
    products = find_product(env, produit, limit=5)
    if not products:
        return {'erreur': f"Aucun produit trouvé pour « {produit} »."}
    out = []
    for p in products:
        rows = env['stock.quant']._read_group(
            [('product_id', '=', p.id), ('location_id.usage', '=', 'internal')],
            ['location_id'], ['quantity:sum', 'reserved_quantity:sum'])
        out.append({
            'produit': p.display_name,
            'total_disponible': round(p.qty_available, 2),
            'prevu': round(p.virtual_available, 2),
            'par_emplacement': [{
                'emplacement': loc.display_name,
                'entrepot': loc.warehouse_id.name or None,
                'societe': loc.company_id.name or None,
                'quantite': round(q, 2), 'reservee': round(r, 2),
            } for loc, q, r in rows if q],
        })
    return {'produits': out}


@tool(
    name='transferts_en_retard',
    description="Livraisons, réceptions ou transferts internes non terminés dont la date prévue est dépassée.",
    parameters={'type': 'object', 'properties': {
        'type': {'type': 'string', 'enum': ['livraison', 'reception', 'interne', 'tous']},
        'entrepot': {'type': 'string'},
        'limite': {'type': 'integer'}}},
    models=('stock.picking',), domain='stock',
)
def transferts_en_retard(env, type='tous', entrepot=None, limite=30):
    Picking = env['stock.picking']
    now = fields.Datetime.now()
    domain = [('state', 'not in', ('done', 'cancel', 'draft')), ('scheduled_date', '<', now)]
    code = {'livraison': 'outgoing', 'reception': 'incoming', 'interne': 'internal'}.get(type)
    if code:
        domain.append(('picking_type_code', '=', code))
    warehouses = _warehouses(env, entrepot)
    if warehouses:
        domain.append(('picking_type_id.warehouse_id', 'in', warehouses.ids))
    pickings = Picking.search(domain, order='scheduled_date asc', limit=_limit(limite, 30, 60))
    return {
        'nombre_total': Picking.search_count(domain),
        'transferts': [{
            'reference': p.name, 'type': p.picking_type_id.display_name,
            'partenaire': p.partner_id.display_name or None, 'origine': p.origin or None,
            'prevu_le': str(p.scheduled_date.date()), 'jours_de_retard': (now - p.scheduled_date).days,
            'etat': selection_label(p, 'state'), 'societe': p.company_id.name,
        } for p in pickings],
    }


# ---------------------------------------------------------------------------
# Achats et fabrication
# ---------------------------------------------------------------------------
@tool(
    name='achats_en_attente',
    description=(
        "Demandes de prix non confirmées, commandes fournisseurs pas encore reçues ou pas encore facturées. "
        "type : 'demandes_de_prix', 'a_recevoir', 'a_facturer' ou 'tous'."
    ),
    parameters={'type': 'object', 'properties': {
        'type': {'type': 'string', 'enum': ['demandes_de_prix', 'a_recevoir', 'a_facturer', 'tous']},
        'fournisseur': {'type': 'string'},
        'limite': {'type': 'integer'}}},
    models=('purchase.order',), domain='achats',
)
def achats_en_attente(env, type='tous', fournisseur=None, limite=20):
    PO = env['purchase.order']
    domains = {
        'demandes_de_prix': [('state', 'in', ('draft', 'sent', 'to approve'))],
        'a_facturer': [('state', '=', 'purchase'), ('invoice_status', '=', 'to invoice')],
    }
    if 'receipt_status' in PO._fields:
        domains['a_recevoir'] = [('state', '=', 'purchase'), ('receipt_status', 'in', ('pending', 'partial'))]
    selected = list(domains) if type in (None, 'tous') else [type]
    partners = find_partner(env, fournisseur, limit=20) if fournisseur else None
    out = {}
    for key in selected:
        if key not in domains:
            out[key] = "Non disponible (application Inventaire non installée)."
            continue
        domain = list(domains[key])
        if partners is not None:
            domain.append(('partner_id', 'child_of', partners.ids))
        orders = PO.search(domain, order='date_order asc', limit=_limit(limite, 20, 50))
        out[key] = {'nombre_total': PO.search_count(domain), 'commandes': [{
            'reference': o.name, 'fournisseur': o.partner_id.display_name,
            'date': str(o.date_order.date()) if o.date_order else None,
            'montant': money(o.amount_total, o.currency_id),
            'etat': selection_label(o, 'state'), 'societe': o.company_id.name,
        } for o in orders]}
    return out


@tool(
    name='fabrications_en_cours',
    description="Ordres de fabrication non terminés (confirmés, en cours, à clôturer), avec la disponibilité des composants.",
    parameters={'type': 'object', 'properties': {'limite': {'type': 'integer'}}},
    models=('mrp.production',), domain='fabrication',
)
def fabrications_en_cours(env, limite=20):
    MO = env['mrp.production']
    domain = [('state', 'in', ('confirmed', 'progress', 'to_close'))]
    orders = MO.search(domain, order='date_start asc', limit=_limit(limite, 20, 50))
    return {'nombre_total': MO.search_count(domain), 'ordres': [{
        'reference': o.name, 'produit': o.product_id.display_name, 'quantite': o.product_qty,
        'etat': selection_label(o, 'state'),
        'composants': o.components_availability or None,
        'debut_prevu': str(o.date_start.date()) if o.date_start else None,
        'societe': o.company_id.name,
    } for o in orders]}


# ---------------------------------------------------------------------------
# Recherche d'un document précis et activité récente
# ---------------------------------------------------------------------------
REFERENCE_MODELS = [
    ('sale.order', 'Commande client'),
    ('purchase.order', 'Commande fournisseur'),
    ('account.move', 'Facture / pièce comptable'),
    ('stock.picking', 'Transfert de stock'),
    ('mrp.production', 'Ordre de fabrication'),
]


def describe_record(record):
    """Résumé lisible d'un document (utilisé aussi par le diagnostic)."""
    model = record._name
    info = {'type': dict(REFERENCE_MODELS).get(model, model), 'reference': record.display_name,
            'modele': model, 'id': record.id}
    if 'state' in record._fields:
        info['etat'] = selection_label(record, 'state')
    if 'company_id' in record._fields:
        info['societe'] = record.company_id.name
    if 'partner_id' in record._fields and record.partner_id:
        info['partenaire'] = record.partner_id.display_name
    if model == 'sale.order':
        info.update({
            'date': str(record.date_order.date()) if record.date_order else None,
            'montant_total': money(record.amount_total, record.currency_id),
            'facturation': selection_label(record, 'invoice_status'),
            'lignes': [{'produit': l.product_id.display_name, 'quantite': l.product_uom_qty,
                        'livree': l.qty_delivered, 'facturee': l.qty_invoiced}
                       for l in record.order_line.filtered(lambda l: not l.display_type)[:20]],
            'factures': record.invoice_ids.mapped('name'),
        })
        if 'delivery_status' in record._fields:
            info['livraison'] = selection_label(record, 'delivery_status')
            info['transferts'] = [{'reference': p.name, 'etat': selection_label(p, 'state')}
                                  for p in record.picking_ids]
    elif model == 'purchase.order':
        info.update({
            'montant_total': money(record.amount_total, record.currency_id),
            'lignes': [{'produit': l.product_id.display_name, 'quantite': l.product_qty,
                        'recue': l.qty_received, 'facturee': l.qty_invoiced}
                       for l in record.order_line.filtered(lambda l: not l.display_type)[:20]],
        })
    elif model == 'account.move':
        info.update({
            'date': str(record.invoice_date) if record.invoice_date else None,
            'echeance': str(record.invoice_date_due) if record.invoice_date_due else None,
            'montant_total': money(record.amount_total, record.currency_id),
            'reste_a_payer': money(record.amount_residual, record.currency_id),
            'paiement': selection_label(record, 'payment_state'),
        })
    elif model == 'stock.picking':
        info.update({
            'operation': record.picking_type_id.display_name,
            'prevu_le': str(record.scheduled_date) if record.scheduled_date else None,
            'origine': record.origin,
            'produits': [{'produit': m.product_id.display_name, 'demande': m.product_uom_qty,
                          'fait': m.quantity, 'etat': selection_label(m, 'state')}
                         for m in record.move_ids[:20]],
        })
    elif model == 'mrp.production':
        info.update({'produit': record.product_id.display_name, 'quantite': record.product_qty,
                     'composants': record.components_availability})
    return info


@tool(
    name='etat_document',
    description=(
        "Retrouve une commande client, une commande fournisseur, une facture, un transfert ou un ordre "
        "de fabrication par sa référence (ex. S00012, P00003, INV/2026/0005, TNG/OUT/00007) "
        "et donne son état détaillé."
    ),
    parameters={'type': 'object', 'properties': {'reference': {'type': 'string'}},
                'required': ['reference']},
)
def etat_document(env, reference):
    reference = (reference or '').strip()
    if not reference:
        return {'erreur': 'Référence vide.'}
    found = []
    for model, _label in REFERENCE_MODELS:
        if model not in env or not env[model].has_access('read'):
            continue
        recs = env[model].search([('name', '=ilike', reference)], limit=3) or \
            env[model].search([('name', 'ilike', reference)], limit=3)
        found.extend(describe_record(r) for r in recs)
    if not found:
        return {'erreur': f"Aucun document accessible ne correspond à « {reference} »."}
    return {'resultats': found[:5]}


@tool(
    name='dernieres_operations',
    description=("Dernières opérations enregistrées : commandes confirmées, factures validées, "
                 "transferts terminés, achats confirmés, fabrications terminées."),
    parameters={'type': 'object', 'properties': {
        'limite': {'type': 'integer', 'description': 'Par catégorie (5 par défaut)'}}},
)
def dernieres_operations(env, limite=5):
    limit = _limit(limite, 5, 20)
    out = {}
    specs = [
        ('commandes_clients', 'sale.order', [('state', '=', 'sale')], 'date_order desc'),
        ('factures_validees', 'account.move',
         [('state', '=', 'posted'), ('move_type', 'in', ('out_invoice', 'in_invoice', 'out_refund', 'in_refund'))],
         'write_date desc'),
        ('transferts_termines', 'stock.picking', [('state', '=', 'done')], 'date_done desc'),
        ('commandes_fournisseurs', 'purchase.order', [('state', '=', 'purchase')], 'date_approve desc'),
        ('fabrications_terminees', 'mrp.production', [('state', '=', 'done')], 'write_date desc'),
    ]
    for key, model, domain, order in specs:
        if model in env and env[model].has_access('read'):
            out[key] = [{'reference': r.display_name, 'modifie_le': str(r.write_date),
                         'par': r.write_uid.name,
                         'societe': r.company_id.name if 'company_id' in r._fields else None}
                        for r in env[model].search(domain, order=order, limit=limit)]
    return out


# ---------------------------------------------------------------------------
# Lecture générique limitée (questions non prévues)
# ---------------------------------------------------------------------------
GENERIC_MODELS = {
    'res.partner': 'Contacts (clients, fournisseurs)',
    'product.product': 'Produits',
    'product.category': 'Catégories de produits',
    'sale.order': 'Commandes clients',
    'purchase.order': 'Commandes fournisseurs',
    'account.move': 'Factures',
    'stock.picking': 'Transferts de stock',
    'stock.warehouse': 'Entrepôts',
    'stock.location': 'Emplacements',
    'mrp.production': 'Ordres de fabrication',
    'mrp.bom': 'Nomenclatures',
    'crm.lead': 'Pistes et opportunités',
    'project.project': 'Projets',
    'project.task': 'Tâches',
    'maintenance.request': 'Demandes de maintenance',
    'maintenance.equipment': 'Équipements',
    'fleet.vehicle': 'Véhicules',
    'res.company': 'Sociétés',
}
SENSITIVE = re.compile(r'(password|passwd|token|secret|key|iban|acc_number|bank|salary|wage|'
                       r'signature|pin|ssn|private|birthday|identification|passport|totp|oauth)', re.I)
SIMPLE_TYPES = ('char', 'text', 'integer', 'float', 'monetary', 'boolean', 'date', 'datetime',
                'selection', 'many2one')


@tool(
    name='rechercher_enregistrements',
    description=(
        "Recherche générique en lecture seule quand aucun autre outil ne convient. Modèles autorisés : "
        + ', '.join(f"{k} ({v})" for k, v in GENERIC_MODELS.items())
        + ". Filtre par texte sur le nom ; champs simples uniquement ; les champs sensibles sont exclus."
    ),
    parameters={'type': 'object', 'properties': {
        'modele': {'type': 'string', 'enum': list(GENERIC_MODELS)},
        'texte': {'type': 'string', 'description': 'Texte recherché dans le nom (optionnel)'},
        'champs': {'type': 'array', 'items': {'type': 'string'},
                   'description': 'Champs techniques à lire (optionnel)'},
        'limite': {'type': 'integer'}}, 'required': ['modele']},
)
def rechercher_enregistrements(env, modele, texte=None, champs=None, limite=10):
    if modele not in GENERIC_MODELS or modele not in env:
        return {'erreur': f"Modèle non autorisé ou non installé : {modele}"}
    Model = env[modele]
    allowed = {name: f for name, f in Model._fields.items()
               if f.type in SIMPLE_TYPES and not SENSITIVE.search(name) and f.store
               and not f.groups and not name.startswith('_')}
    default = [c for c in ('name', 'state', 'partner_id', 'company_id', 'date', 'amount_total') if c in allowed]
    wanted = [c for c in (champs or []) if c in allowed][:12] or default
    rec_name = Model._rec_name or 'name'
    domain = [(rec_name, 'ilike', texte)] if texte and rec_name in Model._fields else []
    records = Model.search(domain, limit=_limit(limite, 10, 30))
    rows = []
    for rec in records:
        row = {'nom': rec.display_name, 'id': rec.id}
        for name in wanted:
            value = rec[name]
            if hasattr(value, '_name'):
                value = value.display_name or None
            elif Model._fields[name].type == 'selection':
                value = selection_label(rec, name)
            elif hasattr(value, 'isoformat'):
                value = str(value)
            row[name] = value
        rows.append(row)
    return {'modele': GENERIC_MODELS[modele], 'nombre_total': Model.search_count(domain),
            'champs_disponibles': sorted(allowed)[:60], 'enregistrements': rows}
