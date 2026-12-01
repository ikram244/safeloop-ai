{
    'name': 'SafeLoop AI',
    'version': '20.0.1.0.0',
    'category': 'Productivity',
    'summary': "Assistant intelligent intégré à l'ERP : données, diagnostic, documentation, alertes, actions",
    'description': """
SafeLoop AI
===========
Assistant intelligent pour les employés de SafeLoop :

* conversation en langage naturel, avec historique ;
* réponses fondées sur les données réelles de l'ERP, avec les droits de l'utilisateur ;
* aide au diagnostic des erreurs (bouton dans les fenêtres d'erreur, base d'erreurs connues) ;
* réponses tirées de la documentation interne, avec citation des sources ;
* alertes (stock bas, commandes non livrées, factures impayées, devis sans réponse) ;
* actions assistées (devis, demandes de prix, activités) toujours confirmées par l'utilisateur.

L'IA n'accède jamais directement à la base : elle demande des outils que le
serveur exécute avec l'utilisateur courant (pas de sudo), dans ses sociétés autorisées.
""",
    'author': 'SafeLoop',
    'license': 'LGPL-3',
    'sequence': 30,
    'depends': ['base', 'web', 'mail'],
    'external_dependencies': {'python': ['requests']},
    'data': [
        'security/safeloop_ai_groups.xml',
        'security/ir.access.csv',
        'data/safeloop_ai_provider_data.xml',
        'data/safeloop_ai_known_error_data.xml',
        'views/safeloop_ai_provider_views.xml',
        'views/safeloop_ai_conversation_views.xml',
        'views/safeloop_ai_tool_log_views.xml',
        'views/safeloop_ai_knowledge_views.xml',
        'data/safeloop_ai_alert_data.xml',
        'views/safeloop_ai_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'safeloop_ai/static/src/**/*',
        ],
    },
    'application': True,
    'installable': True,
}
