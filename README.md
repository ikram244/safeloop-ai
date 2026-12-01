# SafeLoop AI

Assistant intelligent intégré à Odoo 20 pour SafeLoop : conversation en langage naturel,
réponses fondées sur les données réelles de l'ERP (avec les droits de l'utilisateur),
aide au diagnostic des erreurs, documentation interne, alertes et actions assistées.

Le dossier d'étude et de conception décrit l'architecture, la sécurité et les 6 phases.

## Fonctionnalités (6 phases livrées)

| Phase | Contenu |
| --- | --- |
| 1 Socle | Fournisseur d'IA configurable (Groq par défaut), conversations et historique, page Assistant, panneau latéral sur tous les écrans, 3 groupes de sécurité, journal des outils |
| 2 Données ERP | Chiffre d'affaires, meilleurs produits et clients, devis et commandes en attente, factures impayées, stock faible et ruptures, stock d'un produit, transferts en retard, achats en attente, fabrications en cours, état d'un document, dernières opérations, recherche générique limitée |
| 3 Diagnostic | Bouton « Demander à SafeLoop AI » dans les fenêtres d'erreur, diagnostic d'un document (droits, champs obligatoires, sociétés, produits, comptes, stock, lots), vérification des droits, base de 15 erreurs connues modifiable |
| 4 Documentation | Import PDF / Word / texte / Markdown, découpage en passages, recherche plein texte PostgreSQL en français, droits par document, citation du document et de la partie |
| 5 Alertes | Règles (stock bas, commande non livrée, facture échue, devis sans réponse, réception en retard), vérification toutes les heures, activités sur le document, fermeture automatique quand c'est réglé |
| 6 Actions | Devis et demandes de prix en brouillon, activités ; carte « Confirmer / Refuser » ; exécution avec les droits de l'utilisateur ; trace dans l'historique du document et journal |

Actions jamais faites par l'assistant : confirmer une commande, valider une facture, enregistrer un paiement,
valider un transfert de stock, supprimer un enregistrement.

## Installation (PC du serveur Odoo)

Le dossier du module doit s'appeler exactement `safeloop_ai` (avec un tiret bas).

```bat
cd C:\odoo-dev\custom_addons
git clone https://github.com/ikram244/safeloop-ai.git safeloop_ai
```

Puis :

1. Redémarrer le service Odoo (Windows : touche Windows, taper « Services », trouver le service Odoo, clic droit > Redémarrer).
2. Dans Odoo, activer le mode développeur (Paramètres > Activer le mode développeur).
3. Applications > **Mettre à jour la liste des applications**.
4. Chercher **SafeLoop AI** et cliquer sur **Activer**.

Mises à jour suivantes :

```bat
cd C:\odoo-dev\custom_addons\safeloop_ai
git pull
```

Puis redémarrer Odoo et, dans Applications, ouvrir SafeLoop AI > **Mettre à niveau**.

## Configuration

1. SafeLoop AI > Configuration > Fournisseurs d'IA > **Groq**.
2. Coller la clé d'API Groq (créée sur console.groq.com, menu API Keys).
3. **Tester la connexion**. Le bouton **Lister les modèles** affiche les modèles disponibles ;
   le modèle par défaut est `llama-3.3-70b-versatile` (il sait appeler des outils).

## Utilisation

* Icône **SafeLoop AI** dans la barre du haut : panneau latéral sur n'importe quel écran.
* Menu **SafeLoop AI > Assistant** : page complète avec l'historique des conversations.
* Fenêtre d'erreur d'Odoo : bouton **Demander à SafeLoop AI** pour un diagnostic guidé.
* **SafeLoop AI > Connaissances > Documents internes** (responsables) : ajouter les procédures.
* **SafeLoop AI > Alertes** : alertes en cours ; règles dans **Configuration > Règles d'alerte**.

Exemples de questions : « Quel est le chiffre d'affaires de ce mois ? », « Quelles factures clients
sont en retard ? », « Stock du produit Tôle d'acier », « Où en est la commande S00012 ? »,
« Comment faire une demande d'achat ? », « Prépare un devis pour Client X : 10 Support métallique ».

## Sécurité

* L'IA n'accède jamais directement à la base : elle demande des outils exécutés avec
  l'utilisateur courant, sans `sudo`, dans ses sociétés autorisées.
* Chaque utilisateur ne voit que ses conversations.
* Groupes : Utilisateur (tous les employés), Responsable, Administrateur (clé d'API, journaux).
* La clé d'API reste sur le serveur ; chaque appel d'outil est journalisé.

## Structure

```
models/     fournisseur, conversation, message, journal, erreurs connues, documents,
            alertes, actions proposées
services/   client d'API (format OpenAI), registre d'outils, orchestrateur,
            outils : tools_erp (données), tools_diagnostic, tools_docs_alerts, tools_actions
security/   groupes et droits (ir.access)
views/      vues et menus
data/       fournisseur Groq, erreurs connues, règles d'alerte et tâche planifiée
static/     interface OWL : page Assistant, panneau, icône de la barre du haut
```
