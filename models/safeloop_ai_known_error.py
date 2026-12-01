import re
import unicodedata

from odoo import api, fields, models


def _normalize(text):
    text = unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9 ]+', ' ', text)


class SafeloopAiKnownError(models.Model):
    _name = 'safeloop.ai.known.error'
    _description = 'Erreur connue (base de diagnostic SafeLoop AI)'
    _order = 'sequence, name'

    name = fields.Char(string='Erreur', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    application = fields.Char(string='Application', help='Ex. Ventes, Facturation, Inventaire')
    keywords = fields.Char(string='Mots-clés', required=True,
                           help="Mots ou expressions séparés par des virgules, présents dans le message d'erreur.")
    message_example = fields.Text(string="Exemple de message")
    causes = fields.Text(string='Causes possibles', required=True)
    solution = fields.Text(string='Solution', required=True)
    resolved_count = fields.Integer(string='Fois où la solution a aidé', default=0)

    @api.model
    def match(self, message, limit=3):
        norm = _normalize(message)
        scored = []
        for err in self.search([]):
            score = 0
            for kw in (err.keywords or '').split(','):
                kw = _normalize(kw).strip()
                if kw and kw in norm:
                    score += 2 if ' ' in kw else 1
            if score:
                scored.append((score, err))
        scored.sort(key=lambda x: (-x[0], x[1].sequence))
        return [{
            'erreur': e.name, 'application': e.application, 'pertinence': s,
            'causes': e.causes, 'solution': e.solution,
        } for s, e in scored[:limit]]
