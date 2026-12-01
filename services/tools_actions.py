"""Phase 6 : outils qui PROPOSENT des actions.

Aucun de ces outils n'écrit dans les documents de l'entreprise : ils
vérifient les données, puis enregistrent une proposition que l'utilisateur
doit confirmer dans la conversation.
"""
from odoo import fields

from .tool_registry import tool
from .tools_common import find_partner, find_product, money

LINES_SCHEMA = {
    'type': 'array',
    'items': {'type': 'object', 'properties': {
        'produit': {'type': 'string', 'description': 'Nom ou référence interne du produit'},
        'quantite': {'type': 'number'},
        'prix_unitaire': {'type': 'number', 'description': 'Optionnel : sinon le prix habituel est utilisé'},
    }, 'required': ['produit', 'quantite']},
}


def _resolve_lines(env, lignes, flag):
    resolved, problems = [], []
    for line in lignes or []:
        name = (line or {}).get('produit')
        products = find_product(env, name, limit=5)
        if flag in env['product.product']._fields:
            products = products.filtered(flag)
        if not products:
            problems.append(f"Produit introuvable ou non autorisé : « {name} »")
            continue
        exact = products.filtered(lambda p: (p.default_code or '').lower() == (name or '').lower()
                                  or (p.name or '').lower() == (name or '').lower())
        if len(products) > 1 and len(exact) != 1:
            problems.append(f"Plusieurs produits correspondent à « {name} » : "
                            + ', '.join(products.mapped('display_name')))
            continue
        product = exact or products
        try:
            qty = float(line.get('quantite') or 0)
        except (TypeError, ValueError):
            qty = 0
        if qty <= 0:
            problems.append(f"Quantité invalide pour {product.display_name}")
            continue
        price = line.get('prix_unitaire')
        resolved.append({'product_id': product.id, 'product_name': product.display_name,
                         'quantity': qty, 'price_unit': float(price) if price not in (None, '') else None})
    return resolved, problems


def _resolve_partner(env, name, role):
    partners = find_partner(env, name, limit=6)
    if not partners:
        return None, f"Aucun {role} ne correspond à « {name} »."
    exact = partners.filtered(lambda p: (p.name or '').lower() == (name or '').lower())
    if len(partners) > 1 and len(exact) != 1:
        return None, f"Plusieurs {role}s correspondent à « {name} » : " + ', '.join(partners.mapped('display_name'))
    return exact or partners, None


def _summary(partner, lines, currency, note=None):
    rows = [f"- {l['product_name']} × {l['quantity']:g}"
            + (f" à {money(l['price_unit'], currency)}" if l['price_unit'] is not None else ' (prix habituel)')
            for l in lines]
    text = f"Partenaire : {partner.display_name}\n" + '\n'.join(rows)
    if note:
        text += f"\nNote : {note}"
    return text


@tool(
    name='proposer_devis',
    description=(
        "Prépare un DEVIS BROUILLON pour un client. Rien n'est créé tant que l'utilisateur n'a pas cliqué "
        "sur « Confirmer » dans la conversation. Ne confirme jamais la commande."
    ),
    parameters={'type': 'object', 'properties': {
        'client': {'type': 'string'}, 'lignes': LINES_SCHEMA,
        'note': {'type': 'string', 'description': 'Conditions ou remarque (optionnel)'}},
        'required': ['client', 'lignes']},
    models=('sale.order',), domain='actions',
)
def proposer_devis(env, client, lignes, note=None):
    if not env['sale.order'].has_access('create'):
        return {'erreur': "Vous n'avez pas le droit de créer des devis."}
    partner, error = _resolve_partner(env, client, 'client')
    if error:
        return {'erreur': error, 'conseil': "Demander à l'utilisateur de préciser."}
    lines, problems = _resolve_lines(env, lignes, 'sale_ok')
    if problems or not lines:
        return {'erreur': 'Lignes à corriger', 'details': problems or ['Aucune ligne valide.']}
    action = env['safeloop.ai.action'].propose(
        'sale_quotation', f"Devis pour {partner.display_name}",
        _summary(partner, lines, env.company.currency_id, note),
        {'partner_id': partner.id, 'lines': lines, 'note': note})
    return {'proposition_id': action.id, 'statut': 'proposée',
            'a_dire': "Le devis brouillon est prêt : l'utilisateur doit cliquer sur Confirmer pour le créer."}


@tool(
    name='proposer_demande_de_prix',
    description=(
        "Prépare une DEMANDE DE PRIX FOURNISSEUR BROUILLON. Rien n'est créé tant que l'utilisateur n'a pas "
        "cliqué sur « Confirmer ». Ne confirme jamais la commande."
    ),
    parameters={'type': 'object', 'properties': {
        'fournisseur': {'type': 'string'}, 'lignes': LINES_SCHEMA,
        'note': {'type': 'string'}}, 'required': ['fournisseur', 'lignes']},
    models=('purchase.order',), domain='actions',
)
def proposer_demande_de_prix(env, fournisseur, lignes, note=None):
    if not env['purchase.order'].has_access('create'):
        return {'erreur': "Vous n'avez pas le droit de créer des demandes de prix."}
    partner, error = _resolve_partner(env, fournisseur, 'fournisseur')
    if error:
        return {'erreur': error, 'conseil': "Demander à l'utilisateur de préciser."}
    lines, problems = _resolve_lines(env, lignes, 'purchase_ok')
    if problems or not lines:
        return {'erreur': 'Lignes à corriger', 'details': problems or ['Aucune ligne valide.']}
    action = env['safeloop.ai.action'].propose(
        'purchase_rfq', f"Demande de prix à {partner.display_name}",
        _summary(partner, lines, env.company.currency_id, note),
        {'partner_id': partner.id, 'lines': lines, 'note': note})
    return {'proposition_id': action.id, 'statut': 'proposée',
            'a_dire': "La demande de prix est prête : l'utilisateur doit cliquer sur Confirmer pour la créer."}


ACTIVITY_MODELS = ('sale.order', 'purchase.order', 'account.move', 'stock.picking', 'res.partner',
                   'mrp.production', 'product.template', 'crm.lead', 'project.task')


@tool(
    name='proposer_activite',
    description=(
        "Prépare une activité à faire (rappel) sur un document : relancer un client, vérifier une livraison… "
        "Elle est créée seulement après confirmation de l'utilisateur."
    ),
    parameters={'type': 'object', 'properties': {
        'modele': {'type': 'string', 'enum': list(ACTIVITY_MODELS)},
        'reference': {'type': 'string', 'description': 'Référence ou nom du document'},
        'resume': {'type': 'string', 'description': "Titre court de l'activité"},
        'note': {'type': 'string'},
        'echeance': {'type': 'string', 'description': 'Date AAAA-MM-JJ (aujourd\'hui par défaut)'},
        'assigne_a': {'type': 'string', 'description': "Nom de l'utilisateur (l'utilisateur courant par défaut)"},
    }, 'required': ['modele', 'reference', 'resume']},
)
def proposer_activite(env, modele, reference, resume, note=None, echeance=None, assigne_a=None):
    if modele not in ACTIVITY_MODELS or modele not in env:
        return {'erreur': f"Type de document non pris en charge : {modele}"}
    Model = env[modele]
    records = Model.search([(Model._rec_name or 'name', 'ilike', reference)], limit=3)
    if len(records) != 1:
        return {'erreur': f"{len(records)} document(s) trouvé(s) pour « {reference} » ; préciser la référence.",
                'candidats': records.mapped('display_name')}
    if not records._filtered_access('write'):
        return {'erreur': "Vous n'avez pas le droit de modifier ce document, donc pas d'y ajouter une activité."}
    user = env.user
    if assigne_a:
        users = env['res.users'].search([('name', 'ilike', assigne_a), ('share', '=', False)], limit=2)
        if len(users) != 1:
            return {'erreur': f"Utilisateur « {assigne_a} » introuvable ou ambigu."}
        user = users
    try:
        deadline = fields.Date.to_date(echeance) if echeance else fields.Date.context_today(env.user)
    except ValueError:
        return {'erreur': f"Date invalide : {echeance} (format AAAA-MM-JJ)."}
    action = env['safeloop.ai.action'].propose(
        'activity', f"Activité : {resume}",
        f"Document : {records.display_name}\nÀ faire : {resume}\nPour : {user.name}\nÉchéance : {deadline}"
        + (f"\nNote : {note}" if note else ''),
        {'res_model': modele, 'res_id': records.id, 'summary': resume, 'note': note,
         'date_deadline': str(deadline), 'user_id': user.id})
    return {'proposition_id': action.id, 'statut': 'proposée',
            'a_dire': "L'activité est prête : l'utilisateur doit cliquer sur Confirmer."}
