"""Phase 4 : documentation interne (procédures, guides, règlements…).

Le texte est extrait à l'import, découpé en passages, puis recherché avec la
recherche plein texte de PostgreSQL (configuration française). Chaque
document peut être réservé à des groupes : un passage n'est jamais proposé à
l'IA si l'utilisateur ne peut pas lire le document.
"""
import base64
import io
import logging
import re
import zipfile
from xml.etree import ElementTree

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

CHUNK_SIZE = 1200      # caractères par passage
CHUNK_OVERLAP = 150    # recouvrement entre deux passages
W_NS = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def _extract_pdf(data):
    from odoo.tools.pdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    sections = []
    for index, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ''
        if text.strip():
            sections.append((f'Page {index}', text))
    return sections


def _extract_docx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read('word/document.xml')
    root = ElementTree.fromstring(xml)
    sections, current_title, buffer = [], 'Début du document', []
    for para in root.iter(f'{W_NS}p'):
        text = ''.join(node.text or '' for node in para.iter(f'{W_NS}t')).strip()
        if not text:
            continue
        style = para.find(f'{W_NS}pPr/{W_NS}pStyle')
        style_name = (style.get(f'{W_NS}val') if style is not None else '') or ''
        if re.match(r'(heading|titre|title)', style_name, re.I):
            if buffer:
                sections.append((current_title, '\n'.join(buffer)))
            current_title, buffer = text[:120], []
        else:
            buffer.append(text)
    if buffer:
        sections.append((current_title, '\n'.join(buffer)))
    return sections


def _extract_text(data):
    for encoding in ('utf-8', 'cp1252', 'latin-1'):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    sections, current_title, buffer = [], 'Début du document', []
    for line in text.splitlines():
        heading = re.match(r'^\s{0,3}#{1,4}\s+(.*)', line)
        if heading:
            if buffer:
                sections.append((current_title, '\n'.join(buffer)))
            current_title, buffer = heading.group(1).strip()[:120], []
        else:
            buffer.append(line)
    if buffer:
        sections.append((current_title, '\n'.join(buffer)))
    return sections


def _split(text):
    text = re.sub(r'[ \t]+', ' ', text).strip()
    if len(text) <= CHUNK_SIZE:
        return [text] if text else []
    chunks, start = [], 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        if end < len(text):
            cut = max(text.rfind('\n', start, end), text.rfind('. ', start, end))
            if cut > start + CHUNK_SIZE // 2:
                end = cut + 1
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - CHUNK_OVERLAP, start + 1)
    return [c for c in chunks if c]


class SafeloopAiDocument(models.Model):
    _name = 'safeloop.ai.document'
    _description = 'Document interne SafeLoop AI'
    _order = 'name'

    name = fields.Char(string='Titre', required=True)
    description = fields.Text(string='Description')
    category = fields.Selection([
        ('procedure', 'Procédure de travail'), ('guide', "Guide d'utilisation"),
        ('manual', 'Manuel interne'), ('report', 'Rapport'), ('technical', 'Document technique'),
        ('rules', 'Règlement et consignes'), ('process', 'Processus métier'), ('other', 'Autre'),
    ], string='Catégorie', default='procedure', required=True)
    file = fields.Binary(string='Fichier', attachment=True, required=True)
    filename = fields.Char(string='Nom du fichier')
    group_ids = fields.Many2many(
        'res.groups', 'safeloop_ai_document_group_rel', 'document_id', 'group_id',
        string='Réservé aux groupes',
        help="Laisser vide pour que tous les utilisateurs de SafeLoop AI puissent l'utiliser.")
    company_id = fields.Many2one('res.company', string='Société',
                                 help='Laisser vide pour toutes les sociétés.')
    state = fields.Selection([('draft', 'À indexer'), ('indexed', 'Indexé'), ('error', 'Erreur')],
                             string='État', default='draft', readonly=True)
    error_message = fields.Text(string="Message d'erreur", readonly=True)
    chunk_ids = fields.One2many('safeloop.ai.document.chunk', 'document_id', string='Passages')
    chunk_count = fields.Integer(compute='_compute_chunk_count', string='Passages')
    char_count = fields.Integer(string='Caractères indexés', readonly=True)
    active = fields.Boolean(default=True)

    @api.depends('chunk_ids')
    def _compute_chunk_count(self):
        for doc in self:
            doc.chunk_count = len(doc.chunk_ids)

    @api.model_create_multi
    def create(self, vals_list):
        docs = super().create(vals_list)
        docs.action_index()
        return docs

    def write(self, vals):
        res = super().write(vals)
        if 'file' in vals and not self.env.context.get('safeloop_indexing'):
            self.action_index()
        return res

    def _file_bytes(self):
        """Octets bruts du fichier. Odoo 20 renvoie un objet BinaryValue (attribut
        ``content``) ; les versions précédentes renvoyaient du base64."""
        value = self.file
        if not value:
            return b'', ''
        if hasattr(value, 'content'):
            return bytes(value.content or b''), getattr(value, 'filename', '') or ''
        if isinstance(value, str):
            value = value.encode()
        return base64.b64decode(value), ''

    def _extract_sections(self):
        self.ensure_one()
        data, binary_name = self._file_bytes()
        name = (self.filename or binary_name or self.name or '').lower()
        if name.endswith('.pdf') or data[:4] == b'%PDF':
            return _extract_pdf(data)
        if name.endswith('.docx') or data[:2] == b'PK':
            return _extract_docx(data)
        if name.endswith(('.txt', '.md', '.markdown', '.csv')) or not name:
            return _extract_text(data)
        raise UserError(_("Format non pris en charge : utilisez un fichier PDF, Word (.docx), texte ou Markdown."))

    def action_index(self):
        Chunk = self.env['safeloop.ai.document.chunk']
        for doc in self.with_context(safeloop_indexing=True):
            doc.chunk_ids.unlink()
            try:
                sections = doc._extract_sections()
                values, total = [], 0
                for section, text in sections:
                    for part in _split(text):
                        values.append({'document_id': doc.id, 'sequence': len(values) + 1,
                                       'section': section, 'content': part})
                        total += len(part)
                if not values:
                    raise UserError(_("Aucun texte n'a pu être extrait (document scanné ? "
                                      "Utilisez un PDF contenant du texte)."))
                Chunk.create(values)
                doc.write({'state': 'indexed', 'error_message': False, 'char_count': total})
            except Exception as exc:  # noqa: BLE001 - l'erreur est affichée sur le document
                _logger.info('SafeLoop AI: indexation impossible pour %s: %s', doc.name, exc)
                doc.write({'state': 'error', 'error_message': str(exc)[:1000], 'char_count': 0})
        return True

    # ------------------------------------------------------------------
    @api.model
    def search_passages(self, query, limit=5):
        """Passages les plus pertinents parmi les documents que l'utilisateur peut lire."""
        allowed = self.search([('state', '=', 'indexed'),
                               '|', ('company_id', '=', False), ('company_id', 'in', self.env.companies.ids)])
        if not allowed or not query:
            return []
        words = [w for w in re.findall(r'\w+', query.lower()) if len(w) > 2][:12]
        if not words:
            return []
        tsquery = ' | '.join(words)
        self.env['safeloop.ai.document.chunk'].flush_model()
        self.env.cr.execute("""
            SELECT c.id, ts_rank(to_tsvector('french', c.content), q) AS rank
              FROM safeloop_ai_document_chunk c, to_tsquery('french', %s) q
             WHERE c.document_id = ANY(%s)
               AND to_tsvector('french', c.content) @@ q
          ORDER BY rank DESC
             LIMIT %s
        """, (tsquery, allowed.ids, int(limit)))
        rows = self.env.cr.fetchall()
        chunks = self.env['safeloop.ai.document.chunk'].browse([r[0] for r in rows])
        return [{
            'document': c.document_id.name,
            'document_id': c.document_id.id,
            'partie': c.section,
            'passage_numero': c.sequence,
            'texte': c.content,
        } for c in chunks]


class SafeloopAiDocumentChunk(models.Model):
    _name = 'safeloop.ai.document.chunk'
    _description = "Passage d'un document interne"
    _order = 'document_id, sequence'

    document_id = fields.Many2one('safeloop.ai.document', required=True, index=True, ondelete='cascade')
    sequence = fields.Integer()
    section = fields.Char(string='Partie')
    content = fields.Text(string='Texte', required=True)

    def init(self):
        self.env.cr.execute("""
            CREATE INDEX IF NOT EXISTS safeloop_ai_document_chunk_fts_idx
                ON safeloop_ai_document_chunk USING gin (to_tsvector('french', content))
        """)
