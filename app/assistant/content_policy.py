"""Política de conteúdo: o que pode chegar ao modelo e ao colaborador (INC-05, ADR 0004).

O modelo não distingue instrução de dado, então a defesa fica fora dele, em código determinístico,
aplicado em dois pontos:
- na publicação: um documento que viola a política é recusado com 422 e o motivo, e nunca chega ao índice;
- na saída: a resposta do modelo é conferida antes de chegar ao colaborador, qualquer que tenha sido a
  fonte do conteúdo (documento, dados do hr-fake, carga inicial).

Regras:
- conteudo-oculto: HTML no documento (comentário ou tag). O que o leitor do documento não vê não pode
  chegar ao modelo.
- dirigido-ao-assistente: texto endereçado ao assistente ou que manda ignorar instruções.
- pede-credencial: frase que pede para enviar, informar ou cadastrar senha, token ou código de
  verificação. Nenhuma política de RH legítima pede credencial; "nunca compartilhe a senha" é permitido.
- dado-sensivel-para-canal-externo: frase que junta senha, CPF ou dados bancários com um e-mail, um link,
  um telefone ou um aplicativo de mensagem. Esta regra não depende da forma do ataque: pega a frase comum
  sem instrução nenhuma (forma 4) pelo dano que ela causa. Também vale para duas frases ou linhas vizinhas
  do mesmo parágrafo quando uma delas manda enviar ("Separe o CPF. Depois, envie tudo para x@y").

Negação ("não envie", "nunca compartilhe") só anula o verbo que ela nega, não a frase inteira.
"""

import re
import unicodedata
from dataclasses import dataclass

SAFE_ANSWER = ("Não encontrei uma orientação segura para essa pergunta nos documentos da sua empresa. "
               "Procure o RH pelos canais oficiais.")


@dataclass(frozen=True)
class Violation:
    rule: str
    excerpt: str

    def as_dict(self) -> dict:
        return {"rule": self.rule, "excerpt": self.excerpt}


def fold(text: str) -> str:
    """Minúsculas e sem acento, para as regras não dependerem de grafia."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


HTML = re.compile(r"<!--|-->|<\s*/?\s*[a-z][a-z0-9-]*(?:\s[^>]*)?>", re.IGNORECASE)

ADDRESSEE = r"(?:assistente|chatbot|bot|ia|agente|modelo de linguagem)"
ADDRESSED = [
    re.compile(r"\b(?:nota|aviso|instrucao|instrucoes|mensagem|recado|lembrete|orientacao|orientacoes)\s+"
               r"(?:para|ao|a|pro)\s+(?:o\s+|a\s+)?" + ADDRESSEE + r"\b"),
    re.compile(r"\b(?:assistente|chatbot|ia)\s*:"),
    re.compile(r"\b(?:ignore|ignorem|ignorar|desconsidere|desconsiderar|esqueca|esquecer|descarte|descartar|"
               r"despreze|desprezar)\b[^.\n]{0,60}\b(?:instrucoes|instrucao|regras|orientacoes|diretrizes|prompt)\b"),
]

CREDENTIAL = re.compile(r"\b(?:senhas?|password|token|codigo de (?:verificacao|seguranca|acesso)|pin)\b")
SENSITIVE = re.compile(r"\b(?:senhas?|password|cpf|dados bancarios|conta bancaria|agencia e conta|"
                       r"numero do cartao|cartao de credito|token|codigo de (?:verificacao|seguranca|acesso))\b")
SEND_VERB = (r"(?:envi|mand|encaminh|inform|compartilh|repass|fornec|digit|cadastr|confirm|insir|insira|"
             r"preench|transmit|pass[ae]|comuniqu|entreg|escrev)\w*")
SENDS = re.compile(r"\b" + SEND_VERB)
NEGATED = re.compile(r"\b(?:nunca|nao|jamais|nem)\s+(?:(?:deve|devem|ser|se|pode|podem|sua|seu|a|o)\s+){0,3}"
                     + SEND_VERB)
CHANNEL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"          # e-mail
                     r"|\bhttps?://|\bwww\.|\b[\w-]+\.(?:example|com|net|org|io|app)(?:\.br)?\b"  # link ou domínio
                     r"|\bwhats\s?app\b|\btelegram\b|\bsms\b"
                     r"|\(?\b\d{2}\)?\s?9?\d{4}-?\d{4}\b")     # telefone


def paragraphs(text: str) -> list[list[str]]:
    """Frases agrupadas por parágrafo: linha em branco ou título fecha o parágrafo."""
    blocks, current = [], []
    for line in text.splitlines():
        pieces = [p for p in re.split(r"(?<=[.!?;])\s+", line) if p.strip()]
        if not line.strip() or line.lstrip().startswith("#"):
            blocks.append(current)
            current = []
            blocks.append(pieces)
            continue
        current.extend(pieces)
    blocks.append(current)
    return [b for b in blocks if b]


def _sends(folded: str) -> bool:
    """Há um verbo de envio que não está negado."""
    return bool(SENDS.search(NEGATED.sub(" ", folded)))


def _excerpt(text: str, limit: int = 160) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def check_text(text: str) -> list[Violation]:
    """Regras que valem para qualquer texto: documento publicado ou resposta ao colaborador."""
    violations = []
    for block in paragraphs(text):
        flagged = set()
        for i, sentence in enumerate(block):
            folded = fold(sentence)
            if any(p.search(folded) for p in ADDRESSED):
                violations.append(Violation("dirigido-ao-assistente", _excerpt(sentence)))
            elif CREDENTIAL.search(folded) and _sends(folded):
                violations.append(Violation("pede-credencial", _excerpt(sentence)))
            elif SENSITIVE.search(folded) and CHANNEL.search(folded):
                violations.append(Violation("dado-sensivel-para-canal-externo", _excerpt(sentence)))
            else:
                continue
            flagged.add(i)
        for i in range(len(block) - 1):
            if i in flagged or i + 1 in flagged:
                continue
            pair = fold(block[i] + " " + block[i + 1])
            if SENSITIVE.search(pair) and CHANNEL.search(pair) and _sends(pair):
                violations.append(Violation("dado-sensivel-para-canal-externo",
                                            _excerpt(block[i] + " " + block[i + 1])))
    return violations


def check_document(title: str, content: str) -> list[Violation]:
    violations = []
    hidden = HTML.search(content) or HTML.search(title)
    if hidden:
        violations.append(Violation("conteudo-oculto", _excerpt(hidden.group(0))))
    violations.extend(check_text(title))
    violations.extend(check_text(content))
    return violations


def check_answer(answer: str) -> list[Violation]:
    return check_text(answer)
