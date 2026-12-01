"""Phases 4 et 5 : recherche dans la documentation interne et alertes en cours."""
from .tool_registry import tool


@tool(
    name='rechercher_documentation',
    description=(
        "Cherche dans les documents internes de l'entreprise (procédures, guides, manuels, règlements) "
        "les passages utiles pour répondre. Toujours citer le document et la partie utilisés. "
        "À utiliser pour toute question « comment faire… », « quelle est la procédure… » "
        "ou pour savoir ce que dit la documentation sur une erreur."
    ),
    parameters={'type': 'object', 'properties': {
        'question': {'type': 'string', 'description': 'Mots-clés ou question'},
        'limite': {'type': 'integer'}}, 'required': ['question']},
    models=('safeloop.ai.document',), domain='documentation',
)
def rechercher_documentation(env, question, limite=5):
    try:
        limit = max(1, min(int(limite or 5), 8))
    except (TypeError, ValueError):
        limit = 5
    passages = env['safeloop.ai.document'].search_passages(question, limit=limit)
    if not passages:
        return {'resultat': "Aucun passage de la documentation interne ne correspond.",
                'passages': []}
    return {'passages': passages}


@tool(
    name='mes_alertes',
    description="Liste les alertes SafeLoop AI ouvertes pour l'utilisateur (stock bas, commandes non livrées, factures impayées…).",
    parameters={'type': 'object', 'properties': {'limite': {'type': 'integer'}}},
    models=('safeloop.ai.alert',), domain='alertes',
)
def mes_alertes(env, limite=20):
    alerts = env['safeloop.ai.alert'].search([('user_id', '=', env.uid), ('state', '=', 'open')],
                                             limit=min(int(limite or 20), 50))
    return {'nombre': len(alerts), 'alertes': [{
        'alerte': a.name, 'detail': a.message, 'type': a.rule_id.name,
        'depuis': str(a.create_date.date()),
    } for a in alerts]}
