"""Phase 3 : outils de diagnostic.

Ils vérifient des faits sur un enregistrement (droits, champs obligatoires,
cohérence des sociétés, règles métier courantes) pour que l'assistant puisse
distinguer une cause vérifiée d'une simple hypothèse.
"""
from odoo import fields
from odoo.exceptions import AccessError, MissingError

from .tool_registry import tool
from .tools_common import selection_label
from .tools_erp import describe_record

OPERATIONS = {'read': 'lire', 'write': 'modifier', 'create': 'créer', 'unlink': 'supprimer'}
DIAG_MODELS = ('sale.order', 'purchase.order', 'account.move', 'stock.picking', 'mrp.production',
               'res.partner', 'product.product', 'product.template', 'stock.quant',
               'sale.order.line', 'purchase.order.line', 'account.move.line', 'stock.move')


def _problem(problems, gravite, constat, preuve=None, solution=None):
    problems.append({'gravite': gravite, 'constat': constat, 'preuve': preuve, 'piste': solution})


def _model_label(env, model):
    return env['ir.model']._get(model).name if model in env else model


def _check_access(env, record, problems, checked):
    for op, label in OPERATIONS.items():
        if op == 'create':
            allowed = env[record._name].has_access('create')
        else:
            try:
                record.check_access(op)
                allowed = True
            except AccessError:
                allowed = False
        checked.append(f"Droit de {label} : {'oui' if allowed else 'non'}")
        if not allowed and op in ('read', 'write'):
            _problem(problems, 'bloquant',
                     f"Vous n'avez pas le droit de {label} cet enregistrement.",
                     f"Contrôle d'accès Odoo sur {record._name} (opération {op}).",
                     "Demander à un administrateur le groupe nécessaire, ou de faire l'opération.")


def _check_required(record, problems, checked):
    missing = []
    for name, field in record._fields.items():
        if not field.required or not field.store or name in ('id', 'company_id', 'currency_id'):
            continue
        if field.compute and field.readonly:
            continue
        try:
            value = record[name]
        except AccessError:
            continue
        if not value and field.type not in ('boolean', 'integer', 'float', 'monetary'):
            missing.append(field.string or name)
    if missing:
        _problem(problems, 'bloquant', 'Champs obligatoires vides : ' + ', '.join(missing),
                 'Lecture des champs obligatoires du modèle.', 'Compléter ces champs puis réessayer.')
    else:
        checked.append('Champs obligatoires : tous remplis')


def _check_companies(env, record, problems, checked):
    if 'company_id' not in record._fields:
        return
    company = record.company_id
    if company and company not in env.companies:
        _problem(problems, 'bloquant',
                 f"Le document appartient à la société « {company.name} », qui n'est pas cochée "
                 "dans votre sélecteur de sociétés.",
                 f"company_id = {company.name} ; sociétés actives : {', '.join(env.companies.mapped('name'))}",
                 "Cocher cette société dans le sélecteur en haut à droite, ou demander l'accès.")
    else:
        checked.append(f"Société du document : {company.name or 'aucune'} (autorisée)")
    mismatches = []
    for name, field in record._fields.items():
        if field.type != 'many2one' or not field.store or name in ('company_id', 'create_uid', 'write_uid'):
            continue
        try:
            target = record[name]
            if not target or 'company_id' not in target._fields:
                continue
            target_company = target.company_id
        except (AccessError, MissingError):
            continue
        if company and target_company and target_company != company:
            mismatches.append(f"{field.string} « {target.display_name} » appartient à {target_company.name}")
    if mismatches:
        _problem(problems, 'bloquant',
                 "Éléments rattachés à une autre société que le document : " + '; '.join(mismatches),
                 f"Société du document : {company.name}",
                 "Choisir des éléments (entrepôt, journal, client…) de la même société, "
                 "ou corriger leur société dans la configuration.")
    elif company:
        checked.append('Cohérence des sociétés des éléments liés : correcte')


def _check_partner(record, problems, checked, role='client', need_address=False):
    if 'partner_id' not in record._fields:
        return
    partner = record.partner_id
    if not partner:
        _problem(problems, 'bloquant', f"Aucun {role} n'est renseigné.", None, f"Choisir un {role}.")
        return
    if not partner.active:
        _problem(problems, 'bloquant', f"Le {role} « {partner.display_name} » est archivé.",
                 'partner.active = False', f"Désarchiver le {role} ou en choisir un autre.")
    if need_address:
        missing = [label for fname, label in (('street', 'rue'), ('city', 'ville'), ('country_id', 'pays'))
                   if fname in partner._fields and not partner[fname]]
        if missing:
            _problem(problems, 'avertissement',
                     f"Adresse du {role} incomplète : {', '.join(missing)} manquant(s).",
                     f"Fiche contact {partner.display_name}",
                     "Compléter l'adresse dans la fiche du contact (nécessaire pour la livraison et la facture).")
        else:
            checked.append(f"Adresse du {role} : complète")


def _check_order_lines(record, problems, checked, line_field, ok_flag):
    lines = record[line_field].filtered(lambda l: not getattr(l, 'display_type', False))
    if not lines:
        _problem(problems, 'bloquant', 'Le document ne contient aucune ligne de produit.', None,
                 'Ajouter au moins une ligne.')
        return
    issues = []
    for line in lines:
        product = line.product_id
        if not product:
            issues.append(f"ligne « {line.name[:40] if line.name else '?'} » sans produit")
            continue
        if not product.active:
            issues.append(f"{product.display_name} est archivé")
        if ok_flag in product._fields and not product[ok_flag]:
            issues.append(f"{product.display_name} n'est pas autorisé à la "
                          f"{'vente' if ok_flag == 'sale_ok' else 'achat'}")
    if issues:
        _problem(problems, 'bloquant', 'Problèmes sur les lignes : ' + '; '.join(issues[:10]),
                 None, 'Corriger les produits concernés (fiche produit) ou les retirer.')
    else:
        checked.append(f'{len(lines)} ligne(s) : produits actifs et autorisés')


def _diag_sale(env, rec, problems, checked):
    _check_partner(rec, problems, checked, 'client', need_address=True)
    _check_order_lines(rec, problems, checked, 'order_line', 'sale_ok')
    if rec.state == 'cancel':
        _problem(problems, 'bloquant', 'La commande est annulée.', 'state = cancel',
                 "Remettre en devis (bouton « Remettre en devis ») avant de la confirmer.")
    if rec.state == 'sale':
        checked.append('La commande est déjà confirmée')
    if 'warehouse_id' in rec._fields and rec.warehouse_id and rec.warehouse_id.company_id != rec.company_id:
        _problem(problems, 'bloquant',
                 f"L'entrepôt {rec.warehouse_id.name} appartient à {rec.warehouse_id.company_id.name}, "
                 f"pas à {rec.company_id.name}.", 'sale.order.warehouse_id',
                 "Choisir un entrepôt de la même société (onglet Autres informations).")
    if rec.validity_date and rec.state in ('draft', 'sent'):
        if rec.validity_date < fields.Date.context_today(rec):
            _problem(problems, 'avertissement', f"Le devis a expiré le {rec.validity_date}.",
                     'validity_date', "Mettre à jour la date d'expiration si l'offre est toujours valable.")


def _diag_purchase(env, rec, problems, checked):
    _check_partner(rec, problems, checked, 'fournisseur')
    _check_order_lines(rec, problems, checked, 'order_line', 'purchase_ok')
    if rec.state == 'to approve':
        _problem(problems, 'info', "La commande attend une approbation d'un responsable des achats.",
                 'state = to approve', "Demander à un responsable des achats de l'approuver.")


def _diag_move(env, rec, problems, checked):
    is_invoice = rec.move_type != 'entry'
    if is_invoice:
        _check_partner(rec, problems, checked, 'partenaire', need_address=rec.move_type.startswith('out'))
    lines = rec.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
    if is_invoice and not lines:
        _problem(problems, 'bloquant', 'La facture ne contient aucune ligne.', None, 'Ajouter des lignes.')
    no_account = lines.filtered(lambda l: not l.account_id)
    if no_account:
        _problem(problems, 'bloquant',
                 "Lignes sans compte comptable : " + ', '.join(no_account.mapped(lambda l: l.product_id.display_name or l.name or '?')[:5]),
                 'account_move_line.account_id vide',
                 "Définir les comptes de revenus/charges sur la catégorie ou la fiche produit (onglet Comptabilité).")
    elif lines:
        checked.append('Toutes les lignes ont un compte comptable')
    if rec.journal_id and rec.journal_id.company_id != rec.company_id:
        _problem(problems, 'bloquant', f"Le journal {rec.journal_id.name} appartient à une autre société.",
                 None, 'Choisir un journal de la société de la facture.')
    if rec.state == 'posted':
        checked.append(f"Pièce validée ; paiement : {selection_label(rec, 'payment_state')}")
    if rec.state == 'cancel':
        _problem(problems, 'info', 'La pièce est annulée.', 'state = cancel', 'Remettre en brouillon si nécessaire.')


def _diag_picking(env, rec, problems, checked):
    if rec.state in ('confirmed', 'waiting'):
        short = rec.move_ids.filtered(lambda m: m.state in ('confirmed', 'partially_available', 'waiting'))
        _problem(problems, 'bloquant' if rec.picking_type_code == 'outgoing' else 'avertissement',
                 "Produits pas (entièrement) disponibles : " +
                 ', '.join(f"{m.product_id.display_name} (demandé {m.product_uom_qty}, réservé {m.quantity})"
                           for m in short[:8]),
                 f"État du transfert : {selection_label(rec, 'state')}",
                 "Vérifier le stock de l'emplacement source, recevoir la marchandise, "
                 "ou cliquer sur « Vérifier la disponibilité ».")
    elif rec.state == 'assigned':
        checked.append('Transfert prêt : produits réservés')
    tracked = rec.move_ids.filtered(lambda m: m.product_id.tracking in ('lot', 'serial'))
    missing_lots = tracked.move_line_ids.filtered(lambda ml: not ml.lot_id and not ml.lot_name)
    if missing_lots:
        _problem(problems, 'bloquant',
                 'Numéros de lot ou de série manquants pour : ' +
                 ', '.join(set(missing_lots.mapped('product_id.display_name'))),
                 'Produits suivis par lot/série', 'Saisir les lots ou numéros de série dans les opérations détaillées.')
    for loc_field in ('location_id', 'location_dest_id'):
        loc = rec[loc_field]
        if loc.company_id and loc.company_id != rec.company_id:
            _problem(problems, 'bloquant',
                     f"L'emplacement {loc.display_name} appartient à {loc.company_id.name}, "
                     f"pas à {rec.company_id.name}.", loc_field,
                     "Utiliser un emplacement de la même société.")


def _diag_production(env, rec, problems, checked):
    if rec.reservation_state and rec.reservation_state != 'assigned' and rec.state in ('confirmed', 'progress'):
        _problem(problems, 'avertissement', 'Composants pas tous disponibles : ' + (rec.components_availability or ''),
                 f"reservation_state = {rec.reservation_state}", 'Approvisionner les composants manquants.')
    if not rec.bom_id:
        _problem(problems, 'avertissement', 'Aucune nomenclature sur cet ordre de fabrication.', None,
                 'Créer ou choisir une nomenclature pour le produit.')


SPECIFIC = {
    'sale.order': _diag_sale,
    'purchase.order': _diag_purchase,
    'account.move': _diag_move,
    'stock.picking': _diag_picking,
    'mrp.production': _diag_production,
}


@tool(
    name='diagnostiquer_enregistrement',
    description=(
        "Vérifie un enregistrement précis pour trouver la cause d'une erreur ou d'un blocage : droits de "
        "l'utilisateur, champs obligatoires, cohérence des sociétés, client/fournisseur, produits, comptes, "
        "disponibilité du stock, lots. Donner le modèle technique (ex. sale.order) et l'id, ou une référence."
    ),
    parameters={'type': 'object', 'properties': {
        'modele': {'type': 'string', 'description': 'Modèle technique, ex. sale.order, account.move, stock.picking'},
        'id': {'type': 'integer', 'description': "Identifiant de l'enregistrement"},
        'reference': {'type': 'string', 'description': 'Référence (ex. S00012) si l\'id est inconnu'},
    }, 'required': ['modele']},
)
def diagnostiquer_enregistrement(env, modele, id=None, reference=None):
    if modele not in env:
        return {'erreur': f"Modèle inconnu ou application non installée : {modele}"}
    Model = env[modele]
    if not Model.has_access('read'):
        return {'verifie': [], 'problemes': [{
            'gravite': 'bloquant',
            'constat': f"Vous n'avez aucun droit de lecture sur « {_model_label(env, modele)} ».",
            'preuve': f'Contrôle d\'accès sur {modele}', 'piste': "Demander le groupe d'accès à un administrateur."}]}
    record = Model.browse()
    if id:
        record = Model.browse(int(id)).exists()
        if record:
            try:
                record.check_access('read')
            except AccessError:
                return {'problemes': [{'gravite': 'bloquant',
                                       'constat': "Cet enregistrement existe peut-être, mais vous n'avez pas le droit de le lire "
                                                  "(règle d'accès ou autre société).",
                                       'preuve': f'{modele},{id}', 'piste': 'Vérifier la société sélectionnée ou demander l\'accès.'}]}
    elif reference and 'name' in Model._fields:
        record = Model.search([('name', '=ilike', reference.strip())], limit=1)
    if not record:
        return {'erreur': "Enregistrement introuvable (supprimé, autre société non sélectionnée, ou mauvais identifiant)."}

    problems, checked = [], []
    _check_access(env, record, problems, checked)
    _check_required(record, problems, checked)
    _check_companies(env, record, problems, checked)
    specific = SPECIFIC.get(modele)
    if specific:
        try:
            specific(env, record, problems, checked)
        except AccessError as exc:
            _problem(problems, 'avertissement', "Une partie des vérifications n'a pas pu être faite (droits insuffisants).", str(exc)[:200])
    try:
        summary = describe_record(record)
    except AccessError:
        summary = {'reference': record.display_name}
    return {
        'document': summary,
        'verifie_sans_probleme': checked,
        'problemes_trouves': problems,
        'conclusion': ("Aucun problème détecté par les vérifications automatiques : la cause est ailleurs "
                       "(règle métier spécifique, configuration). Demander le message d'erreur exact.")
        if not problems else f"{len(problems)} problème(s) trouvé(s).",
    }


@tool(
    name='verifier_droits_utilisateur',
    description=("Indique ce que l'utilisateur connecté peut faire sur un type de document (lire, créer, modifier, "
                 "supprimer), ses groupes liés et ses sociétés autorisées. Utile pour une erreur d'accès."),
    parameters={'type': 'object', 'properties': {
        'modele': {'type': 'string', 'description': 'Modèle technique, ex. sale.order'}}, 'required': ['modele']},
)
def verifier_droits_utilisateur(env, modele):
    if modele not in env:
        return {'erreur': f"Modèle inconnu ou application non installée : {modele}"}
    Model = env[modele]
    rights = {label: Model.has_access(op) for op, label in OPERATIONS.items()}
    module_prefix = modele.split('.')[0]
    groups = env.user.all_group_ids if 'all_group_ids' in env.user._fields else env.user.group_ids
    related = [g.display_name for g in groups if module_prefix in (g.get_external_id().get(g.id) or '')
               or module_prefix in (g.display_name or '').lower()]
    return {
        'document': _model_label(env, modele),
        'droits': rights,
        'groupes_lies': related[:15],
        'societes_autorisees': env.user.company_ids.mapped('name'),
        'societes_selectionnees': env.companies.mapped('name'),
    }


@tool(
    name='rechercher_erreur_connue',
    description=("Cherche dans la base des erreurs connues de l'entreprise les causes et solutions "
                 "correspondant à un message d'erreur Odoo."),
    parameters={'type': 'object', 'properties': {
        'message': {'type': 'string', 'description': "Message d'erreur affiché, ou mots-clés"}},
        'required': ['message']},
    models=('safeloop.ai.known.error',),
)
def rechercher_erreur_connue(env, message):
    return {'erreurs_connues': env['safeloop.ai.known.error'].match(message, limit=3)}
