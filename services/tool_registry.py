"""Registre des outils que l'IA peut demander.

Chaque outil est une fonction Python ``fn(env, **arguments) -> dict``
déclarée avec :func:`tool`. Règles imposées à tous les outils :

* ils reçoivent ``env`` de l'utilisateur courant et ne doivent JAMAIS
  appeler ``sudo()`` : les droits d'accès, les règles d'enregistrement et
  les sociétés autorisées d'Odoo s'appliquent donc normalement ;
* ils renvoient un dictionnaire court et sérialisable en JSON (des chiffres
  déjà calculés plutôt que des enregistrements bruts) ;
* ils déclarent les modèles Odoo dont ils ont besoin : l'outil n'est proposé
  à l'IA que si ces modèles existent (application installée) et sont
  lisibles par l'utilisateur.
"""
import logging

from odoo import fields

_logger = logging.getLogger(__name__)

_TOOLS = {}


class Tool:
    def __init__(self, fn, name, description, parameters, models, domain):
        self.fn = fn
        self.name = name
        self.description = description
        self.parameters = parameters or {'type': 'object', 'properties': {}}
        self.models = tuple(models or ())
        self.domain = domain

    def is_available(self, env):
        for model_name in self.models:
            if model_name not in env:
                return False
            if not env[model_name].has_access('read'):
                return False
        return True

    def schema(self):
        return {
            'type': 'function',
            'function': {
                'name': self.name,
                'description': self.description,
                'parameters': _nullable_optionals(self.parameters),
            },
        }

    def call(self, env, arguments):
        # Les paramètres envoyés à null par le modèle prennent leur valeur par défaut.
        clean = {k: v for k, v in (arguments or {}).items() if v is not None}
        return self.fn(env, **clean)


def _nullable_optionals(parameters):
    """Autorise null pour les paramètres facultatifs : certains modèles envoient
    null au lieu d'omettre le paramètre, et les fournisseurs valident le schéma."""
    import copy
    params = copy.deepcopy(parameters or {'type': 'object', 'properties': {}})
    required = set(params.get('required') or [])
    for name, prop in (params.get('properties') or {}).items():
        if name in required or 'type' not in prop:
            continue
        types = prop['type'] if isinstance(prop['type'], list) else [prop['type']]
        if ('integer' in types or 'number' in types) and 'string' not in types:
            types = types + ['string']  # certains modèles envoient "10" au lieu de 10
        if 'null' not in types:
            types = types + ['null']
        prop['type'] = types
        if 'enum' in prop and None not in prop['enum']:
            prop['enum'] = list(prop['enum']) + [None]
    return params


def tool(name, description, parameters=None, models=(), domain='general'):
    """Décorateur qui enregistre une fonction comme outil de l'assistant."""

    def decorator(fn):
        if name in _TOOLS:
            _logger.warning('SafeLoop AI: outil %s redéfini', name)
        _TOOLS[name] = Tool(fn, name, description, parameters, models, domain)
        return fn

    return decorator


def get_tool(name):
    return _TOOLS.get(name)


def available_tools(env):
    """Outils utilisables par l'utilisateur de ``env``."""
    return [t for t in _TOOLS.values() if t.is_available(env)]


# ---------------------------------------------------------------------------
# Outils de base (phase 1)
# ---------------------------------------------------------------------------

@tool(
    name='contexte_utilisateur',
    description=(
        "Donne le nom de l'utilisateur connecté, sa langue, sa société active, "
        "les sociétés auxquelles il a accès, la date du jour et les applications "
        "installées. À utiliser quand la réponse dépend de qui est l'utilisateur "
        "ou de ce qui est installé."
    ),
)
def contexte_utilisateur(env):
    user = env.user
    apps = env['ir.module.module'].search_read(
        [('state', '=', 'installed'), ('application', '=', True)], ['shortdesc'],
    ) if env['ir.module.module'].has_access('read') else []
    return {
        'utilisateur': user.name,
        'langue': user.lang,
        'societe_active': env.company.name,
        'societes_autorisees': env.companies.mapped('name'),
        'date_du_jour': str(fields.Date.context_today(user)),
        'applications_installees': sorted(a['shortdesc'] for a in apps),
    }
