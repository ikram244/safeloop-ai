"""Fonctions partagées par les outils : périodes, montants, recherche par nom."""
from datetime import date, datetime, time, timedelta

from dateutil.relativedelta import relativedelta

from odoo import fields

PERIOD_HELP = (
    "Période : 'aujourd_hui', 'cette_semaine', 'ce_mois', 'mois_dernier', 'ce_trimestre', "
    "'cette_annee', 'annee_derniere', ou des dates exactes avec date_debut / date_fin (AAAA-MM-JJ)."
)

PERIOD_PARAMS = {
    'periode': {'type': 'string', 'description': PERIOD_HELP},
    'date_debut': {'type': 'string', 'description': 'Date de début AAAA-MM-JJ (optionnelle)'},
    'date_fin': {'type': 'string', 'description': 'Date de fin AAAA-MM-JJ incluse (optionnelle)'},
}


def today(env):
    return fields.Date.context_today(env.user)


def resolve_period(env, periode=None, date_debut=None, date_fin=None, default='ce_mois'):
    """Renvoie (début, fin) en dates incluses."""
    if date_debut or date_fin:
        start = fields.Date.to_date(date_debut) if date_debut else date(1970, 1, 1)
        end = fields.Date.to_date(date_fin) if date_fin else today(env)
        return start, end
    t = today(env)
    p = (periode or default or '').lower().replace("'", '_').replace(' ', '_')
    if p in ('aujourd_hui', 'aujourdhui', 'today'):
        return t, t
    if p in ('cette_semaine', 'semaine'):
        start = t - timedelta(days=t.weekday())
        return start, start + timedelta(days=6)
    if p in ('mois_dernier', 'mois_precedent'):
        start = (t.replace(day=1) - relativedelta(months=1))
        return start, t.replace(day=1) - timedelta(days=1)
    if p in ('ce_trimestre', 'trimestre'):
        month = 3 * ((t.month - 1) // 3) + 1
        start = t.replace(month=month, day=1)
        return start, start + relativedelta(months=3) - timedelta(days=1)
    if p in ('cette_annee', 'annee'):
        return t.replace(month=1, day=1), t.replace(month=12, day=31)
    if p in ('annee_derniere', 'annee_precedente'):
        return t.replace(year=t.year - 1, month=1, day=1), t.replace(year=t.year - 1, month=12, day=31)
    # par défaut : ce mois
    start = t.replace(day=1)
    return start, start + relativedelta(months=1) - timedelta(days=1)


def dt_bounds(start, end):
    """Bornes datetime pour filtrer un champ Datetime sur des dates incluses."""
    return datetime.combine(start, time.min), datetime.combine(end, time.max)


def money(amount, currency):
    amount = round(amount or 0.0, 2)
    symbol = currency.name if currency else ''
    return f"{amount:,.2f} {symbol}".replace(',', ' ').strip()


def find_partner(env, name, limit=5):
    if not name:
        return env['res.partner']
    return env['res.partner'].search(
        ['|', '|', ('name', 'ilike', name), ('ref', '=ilike', name), ('email', 'ilike', name)],
        limit=limit)


def find_product(env, name, limit=5):
    if not name:
        return env['product.product']
    return env['product.product'].search(
        ['|', ('name', 'ilike', name), ('default_code', '=ilike', name)], limit=limit)


def company_currency(env):
    return env.company.currency_id


def model_installed(env, model_name):
    return model_name in env


def selection_label(record, field_name):
    field = record._fields[field_name]
    value = record[field_name]
    return dict(field._description_selection(record.env)).get(value, value)
