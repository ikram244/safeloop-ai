"""Client minimal pour les API de chat au format OpenAI.

Groq, OpenAI, Mistral et Ollama exposent tous l'endpoint
``POST {base_url}/chat/completions`` avec le même format de messages et
d'outils (« function calling »). Changer de fournisseur revient donc à
changer l'URL, le modèle et la clé dans les paramètres du module.
"""
import json
import logging
import time

import requests

_logger = logging.getLogger(__name__)


class LLMError(Exception):
    """Erreur lisible par l'utilisateur, renvoyée par le fournisseur d'IA."""

    def __init__(self, message, status=None, retryable=False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


class LLMResponse:
    """Réponse normalisée d'un appel au modèle."""

    def __init__(self, content, tool_calls, usage, duration_ms, model):
        self.content = content or ''
        self.tool_calls = tool_calls or []
        self.usage = usage or {}
        self.duration_ms = duration_ms
        self.model = model

    @property
    def prompt_tokens(self):
        return self.usage.get('prompt_tokens', 0)

    @property
    def completion_tokens(self):
        return self.usage.get('completion_tokens', 0)


class LLMClient:
    def __init__(self, base_url, api_key, model, timeout=60, temperature=0.2, max_tokens=1500):
        self.base_url = (base_url or '').rstrip('/')
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.temperature = temperature
        self.max_tokens = max_tokens

    def _headers(self):
        headers = {'Content-Type': 'application/json'}
        if self.api_key:
            headers['Authorization'] = f'Bearer {self.api_key}'
        return headers

    def chat(self, messages, tools=None, retries=1):
        """Envoie la conversation au modèle et renvoie un :class:`LLMResponse`.

        ``tools`` est la liste des outils au format OpenAI ; le modèle peut
        répondre par du texte ou demander un ou plusieurs appels d'outils.
        """
        payload = {
            'model': self.model,
            'messages': messages,
            'temperature': self.temperature,
            'max_tokens': self.max_tokens,
        }
        if tools:
            payload['tools'] = tools
            payload['tool_choice'] = 'auto'

        attempt = 0
        while True:
            attempt += 1
            start = time.monotonic()
            try:
                resp = requests.post(
                    f'{self.base_url}/chat/completions',
                    headers=self._headers(),
                    data=json.dumps(payload),
                    timeout=self.timeout,
                )
            except requests.Timeout:
                raise LLMError("Le fournisseur d'IA n'a pas répondu à temps.", retryable=True)
            except requests.RequestException as exc:
                _logger.warning('SafeLoop AI: connexion impossible au fournisseur: %s', exc)
                raise LLMError(
                    "Impossible de joindre le fournisseur d'IA. Vérifiez la connexion Internet du serveur.",
                    retryable=True,
                )
            duration_ms = int((time.monotonic() - start) * 1000)

            if (resp.status_code == 400 and attempt <= 2
                    and 'tool call validation failed' in resp.text.lower()):
                _logger.info('SafeLoop AI: appel d\'outil mal formé refusé par le fournisseur, nouvel essai')
                continue
            if resp.status_code == 429 and attempt <= retries:
                # Limite de débit : on attend un peu et on réessaie une fois.
                wait = min(float(resp.headers.get('retry-after', 2) or 2), 10)
                time.sleep(wait)
                continue
            if resp.status_code >= 400:
                raise self._error_from_response(resp)

            data = resp.json()
            choice = (data.get('choices') or [{}])[0]
            message = choice.get('message') or {}
            return LLMResponse(
                content=message.get('content'),
                tool_calls=message.get('tool_calls'),
                usage=data.get('usage'),
                duration_ms=duration_ms,
                model=data.get('model', self.model),
            )

    def list_models(self):
        """Renvoie les identifiants des modèles proposés par le fournisseur."""
        try:
            resp = requests.get(f'{self.base_url}/models', headers=self._headers(), timeout=20)
        except requests.RequestException:
            raise LLMError("Impossible de joindre le fournisseur d'IA.", retryable=True)
        if resp.status_code >= 400:
            raise self._error_from_response(resp)
        return sorted(m.get('id') for m in resp.json().get('data', []) if m.get('id'))

    @staticmethod
    def _error_from_response(resp):
        try:
            detail = resp.json().get('error', {})
            detail = detail.get('message') if isinstance(detail, dict) else str(detail)
        except ValueError:
            detail = resp.text[:300]
        if resp.status_code in (401, 403):
            msg = "Clé d'API refusée par le fournisseur d'IA. Vérifiez la clé dans Configuration."
        elif resp.status_code == 404:
            msg = "Modèle ou adresse introuvable chez le fournisseur d'IA. Vérifiez le modèle choisi."
        elif resp.status_code == 429:
            msg = "Limite d'utilisation du fournisseur d'IA atteinte. Réessayez dans un instant."
        else:
            msg = "Le fournisseur d'IA a renvoyé une erreur (%s)." % resp.status_code
        _logger.warning('SafeLoop AI: erreur fournisseur %s: %s', resp.status_code, detail)
        return LLMError(f'{msg}\nDétail : {detail}' if detail else msg,
                        status=resp.status_code, retryable=resp.status_code in (429, 500, 502, 503))
