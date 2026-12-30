"""Langue des textes montrés à l'utilisateur : français (texte source) ou anglais.

Les libellés des réglages, les descriptions de la fiche de veille et les messages renvoyés à la
page Whoosh Memory sont écrits en français dans le code ; :data:`EN` en donne la traduction
anglaise, avec le texte français pour clé. Toute langue autre que le français affiche l'anglais.

- :func:`tr` traduit un texte fixe ;
- :func:`tr_message` traduit aussi un message construit (``f"chemin introuvable : {path}"``) :
  les clés qui contiennent ``{0}``, ``{1}``… sont des modèles, comparés au message entier ;
- :func:`localize_fields` traduit un schéma de réglages (libellés, descriptions, choix) ;
- :func:`hermes_language` lit la langue choisie dans Hermes (``display.language`` de
  ``config.yaml``), celle de la page de configuration de Hermes.

Les textes destinés au modèle (descriptions des outils, consignes, skills) ne passent pas par
ce module.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

FR = "fr"
EN_CODE = "en"


def normalize(lang: Any) -> str:
    """``fr`` pour toute variante du français, ``en`` sinon (langue absente comprise)."""
    return FR if re.match(r"^\s*fr", str(lang or ""), flags=re.I) else EN_CODE


def hermes_language(hermes_home: Optional[Path] = None) -> str:
    """Langue de l'interface de Hermes : ``display.language``, sinon ``LANG``, sinon anglais."""
    from .hermes_config import read_config

    display = read_config(hermes_home).get("display")
    lang = display.get("language") if isinstance(display, dict) else None
    if lang:
        return normalize(lang)
    return normalize(os.environ.get("LC_ALL") or os.environ.get("LANG") or "")


def tr(text: str, lang: str) -> str:
    """Traduction d'un texte fixe ; inchangé en français ou s'il n'est pas au catalogue."""
    if normalize(lang) == FR or not text:
        return text
    return EN.get(text, text)


@lru_cache(maxsize=None)
def _templates() -> tuple[tuple[re.Pattern[str], str], ...]:
    out = []
    for key, value in EN.items():
        if "{0}" not in key:
            continue
        pattern = re.escape(key)
        for i in range(10):
            pattern = pattern.replace(re.escape("{%d}" % i), f"(?P<a{i}>.+?)")
        out.append((re.compile(pattern + r"\Z", flags=re.S), value))
    return tuple(out)


def tr_message(message: str, lang: str) -> str:
    """Traduction d'un message, fixe ou construit à partir d'un modèle du catalogue."""
    if normalize(lang) == FR or not message:
        return message
    if message in EN:
        return EN[message]
    for pattern, value in _templates():
        match = pattern.match(message)
        if match:
            out = value
            for name, part in match.groupdict().items():
                out = out.replace("{%s}" % name[1:], tr_message(part, lang))
            return out
    return message


def localize_fields(fields: list[dict[str, Any]], lang: str) -> list[dict[str, Any]]:
    """Copie traduite d'un schéma de réglages (``label``, ``description``, ``choice_labels``)."""
    if normalize(lang) == FR:
        return fields
    out = []
    for field in fields:
        f = dict(field)
        for key in ("label", "description"):
            if f.get(key):
                f[key] = tr(f[key], lang)
        if isinstance(f.get("choice_labels"), dict):
            f["choice_labels"] = {k: tr(v, lang) for k, v in f["choice_labels"].items()}
        if isinstance(f.get("servers"), list):
            f["servers"] = [dict(s, reason=tr_message(s.get("reason") or "", lang))
                            for s in f["servers"]]
        out.append(f)
    return out


#: Catalogue anglais, clé = texte français. ``{0}``, ``{1}``… : parties variables d'un message.
EN: dict[str, str] = {
    # -- réglages : sections ---------------------------------------------------------------
    "Modèle de vision (photos)": "Vision model (photos)",
    "Collections": "Collections",
    "Indexer les conversations": "Index conversations",
    "Synchroniser MEMORY.md et USER.md": "Sync MEMORY.md and USER.md",
    "Archiver les entrées retirées": "Archive removed entries",
    "Poids des archives au rappel": "Weight of archives in the recall",
    "Souvenirs injectés au plus": "Memories injected, at most",
    "Taille max du rappel (caractères)": "Recall size limit (characters)",
    "Profil d'outils": "Tool profile",
    "Outils de diagnostic": "Diagnostic tools",
    "Intégration codemode": "Codemode integration",
    "Indexer les skills": "Index skills",
    "Taille max d'un fichier de skill (Ko)": "Skill file size limit (KB)",
    "Portée du rappel": "Recall scope",
    "Utilisateurs admin": "Admin users",
    "Rappel automatique": "Automatic recall",
    "Ce qui est injecté avant chaque tour.": "What is injected before each turn.",
    "Recherche": "Search",
    "Mots, sens, synonymes et classement.": "Words, meaning, synonyms and ranking.",
    "Faits et entités": "Facts and entities",
    "Extraction en fin de conversation par le modèle auxiliaire de Hermes.": "Extracted at the "
    "end of a conversation by Hermes' auxiliary model.",
    "Contenu indexé": "Indexed content",
    "Ce qui entre dans la mémoire.": "What goes into memory.",
    "Limites et options des collections.": "Collection limits and options.",
    "Confidentialité et accès": "Privacy and access",
    "Qui voit quoi.": "Who sees what.",
    "Outils et intégrations": "Tools and integrations",
    "Ce que l'agent reçoit.": "What the agent gets.",
    "Fournisseur": "Provider",
    "Photos et vidéos": "Photos and videos",
    "Résumé court de chaque document des collections": "Short summary of each collection document",
    "Le modèle auxiliaire de Hermes résume chaque document en une phrase (tâche "
    "whoosh_memory_summaries), en arrière-plan après chaque indexation. Le rappel montre ce "
    "résumé au lieu d'un extrait, et la recherche l'ajoute aux résultats. Un appel au modèle par "
    "document nouveau ou modifié ; les photos sont ignorées.":
        "Hermes' auxiliary model summarizes each document in one sentence (task "
        "whoosh_memory_summaries), in the background after each indexing. The recall shows this "
        "summary instead of an excerpt, and search adds it to the results. One model call per "
        "new or changed document; photos are skipped.",
    "Résumés par passage": "Summaries per run",
    "Nombre maximal de documents résumés à chaque passage ; le reste suit aux passages suivants.":
        "Maximum number of documents summarized per run; the rest follow in later runs.",
    "Modèle de reclassement": "Reranking model",
    "Vide : aucun. Sinon un cross-encoder local de libembedding-ng (conseillé : "
    "onnx-community/gte-multilingual-reranker-base) relit les premiers résultats avec la "
    "question et les remet dans l'ordre. Plus précis, mais plus lent sur CPU "
    "(voir BENCHMARKS.md) : appliqué "
    "aux outils de recherche et à la synthèse, au rappel automatique seulement si « Reclasser "
    "aussi le rappel » est coché.":
        "Empty: none. Otherwise a local libembedding-ng cross-encoder (recommended: "
        "onnx-community/gte-multilingual-reranker-base) rereads the top results with the question "
        "and reorders them. More precise but slower on CPU (see BENCHMARKS.md): applied to the "
        "search tools and synthesis, to the automatic recall only if \"Rerank the automatic "
        "recall too\" is checked.",
    "Candidats à reclasser": "Candidates to rerank",
    "Nombre de premiers résultats relus par le modèle de reclassement.":
        "Number of top results reread by the reranking model.",
    "Reclasser aussi le rappel automatique": "Rerank the automatic recall too",
    "Applique le reclassement au rappel avant chaque message (ajoute sa latence à chaque tour).":
        "Applies reranking to the recall before each message (adds its latency to every turn).",
    "Réécrire les messages longs pour le rappel": "Rewrite long messages for the recall",
    "Pour un message long (collage, consigne détaillée), le modèle auxiliaire de Hermes en tire "
    "une courte question de recherche avant le rappel (tâche memory_query_rewrite, la même pour "
    "tous les fournisseurs de mémoire). Un appel au modèle par message long ; en cas d'échec, le "
    "message est cherché tel quel.":
        "For a long message (a paste, detailed instructions), Hermes' auxiliary model turns it "
        "into a short search question before the recall (task memory_query_rewrite, shared by "
        "all memory providers). One model call per long message; on failure, the message is "
        "searched as is.",
    "Longueur à partir de laquelle réécrire (caractères)":
        "Length from which to rewrite (characters)",
    "Les messages plus courts sont cherchés tels quels.": "Shorter messages are searched as is.",
    "Consolider dès N faits nouveaux": "Consolidate after N new facts",
    "La consolidation des faits passe une fois par jour ; elle passe aussi plus tôt quand au "
    "moins ce nombre de faits a été ajouté ou modifié depuis la dernière (au plus une fois par "
    "heure). 0 = seulement une fois par jour.":
        "Fact consolidation runs once a day; it also runs earlier when at least this many facts "
        "were added or changed since the last run (at most once an hour). 0 = once a day only.",
    "Mémoire visuelle (médias reçus)": "Visual memory (received media)",
    "Photos, GIF et vidéos qu'un utilisateur envoie à l'agent. Hermes les efface de son cache au "
    "bout de 24 h. auto : chaque média reçu est copié, décrit par le modèle de vision et gardé "
    "comme souvenir de la conversation (visible seulement là où il a été reçu) ; tool : l'agent "
    "décide avec whoosh_media_keep ; off : rien n'est gardé.":
        "Photos, GIFs and videos a user sends the agent. Hermes deletes them from its cache "
        "after 24 h. auto: each received media is copied, described by the vision model and kept "
        "as a memory of the conversation (visible only where it was received); tool: the agent "
        "decides with whoosh_media_keep; off: nothing is kept.",
    "Outil MCP pour décrire les vidéos et GIF reçus":
        "MCP tool to describe received videos and GIFs",
    "Outil du serveur MCP de vision qui accepte une vidéo (ex. analyze_animation_json). Vide : les "
    "vidéos reçues sont gardées sans description.":
        "Tool of the MCP vision server that accepts a video (e.g. analyze_animation_json). Empty: "
        "received videos are kept without a description.",
    "Retenir les actions de l'agent": "Remember the agent's actions",
    "À chaque tour, les outils appelés par l'agent (sauf ceux de la mémoire) et leur résultat, "
    "réussite ou échec avec l'erreur, sont résumés en un souvenir. Un échec peut ressortir au "
    "rappel automatique (« cette commande a déjà échoué ») ; le reste se cherche à la demande.":
        "At each turn, the tools the agent called (except the memory ones) and their result, "
        "success or failure with the error, are summarized as a memory. A failure can come up "
        "in the automatic recall (\"this command already failed\"); the rest is searchable on "
        "demand.",
    "Profil de l'utilisateur dans le rappel": "User profile in the recall",
    "En conversation privée, met en tête du rappel ce que les faits disent de la personne qui "
    "écrit (contraintes, préférences, objectifs), ou le résumé « user » écrit par la "
    "consolidation. Jamais dans un groupe. Demande les faits tirés des conversations ; sans appel "
    "au modèle.":
        "In private chats, puts at the top of the recall what the facts say about the person "
        "writing (constraints, preferences, goals), or the \"user\" summary written by the "
        "consolidation. Never in a group. Requires facts learned from conversations; no model "
        "call.",
    "Taille du profil (caractères)": "Profile size (characters)",
    "Budget du profil de l'utilisateur dans le rappel.":
        "Budget of the user profile in the recall.",
    "Outil de synthèse (whoosh_reflect)": "Synthesis tool (whoosh_reflect)",
    "Donne à l'agent un outil qui répond à une question en combinant plusieurs souvenirs (ce qui "
    "a changé, ce qui a été décidé, une chronologie), avec les souvenirs utilisés et ce qui "
    "manque. Chaque usage fait un appel au modèle auxiliaire de Hermes (tâche "
    "whoosh_memory_reflect).":
        "Gives the agent a tool that answers a question by combining several memories (what "
        "changed, what was decided, a timeline), with the memories used and what is missing. "
        "Each use makes one call to Hermes' auxiliary model (task whoosh_memory_reflect).",
    "Bonus des souvenirs récents": "Bonus for recent memories",
    "Un souvenir tout récent gagne jusqu'à ce pourcentage (0.2 = +20 %) ; le bonus diminue de "
    "moitié tous les « Demi-vie » jours. 0 = aucun. Un fait confirmé dans plus de deux "
    "conversations gagne aussi un peu (jusqu'à +20 %).":
        "A brand-new memory gains up to this share (0.2 = +20%); the bonus halves every "
        "\"half-life\" days. 0 = none. A fact confirmed in more than two conversations also "
        "gains a little (up to +20%).",
    "Demi-vie du bonus de récence (jours)": "Recency bonus half-life (days)",
    "Au bout de ce nombre de jours, le bonus de récence est divisé par deux.":
        "After this many days, the recency bonus is halved.",
    "Retenir le travail des sous-agents": "Remember sub-agent work",
    "Quand l'agent confie une tâche à un sous-agent, la tâche et le résultat deviennent un "
    "souvenir de la conversation.":
        "When the agent hands a task to a sub-agent, the task and its result become a memory of "
        "the conversation.",
    "Aider le résumé de compression": "Help the compression summary",
    "Quand Hermes compresse une longue conversation, le plugin lui donne les faits et notes déjà "
    "connus qui la concernent, pour que le résumé les garde. Sans appel au modèle.":
        "When Hermes compresses a long conversation, the plugin gives it the facts and notes "
        "already known about it, so the summary keeps them. No model call.",
    "Journal des accès": "Access log",
    "Note chaque lecture de la mémoire (outils de recherche, rappel automatique) et chaque accès "
    "d'un autre agent à une collection partagée : date, agent, utilisateur, requête (secrets "
    "masqués), nombre de résultats. Visible dans le tableau de bord ; fichier limité à 2 Mo.":
        "Records every read of the memory (search tools, automatic recall) and every access by "
        "another agent to a shared collection: date, agent, user, query (secrets masked), number "
        "of results. Shown in the dashboard; file capped at 2 MB.",
    "collection partagée par un autre agent : lecture seule":
        "collection shared by another agent: read-only",
    "Entités et relations": "Entities and relations",
    "Avec les faits, le même appel au modèle relève les personnes, projets, lieux et outils "
    "nommés et leurs liens (« Lina travaille sur whoosh-ng »), avec leurs tours sources. Chaque "
    "entité devient un souvenir cherchable ; l'agent les consulte avec whoosh_entities. Demande "
    "les faits tirés des conversations.":
        "Along with facts, the same model call picks out the people, projects, places and tools "
        "named and how they relate (\"Lina works on whoosh-ng\"), with their source turns. Each "
        "entity becomes a searchable memory; the agent reads them with whoosh_entities. Requires "
        "facts learned from conversations.",
    "Consolidation des faits par le modèle": "Fact consolidation by the model",
    "Une fois par jour au démarrage, le modèle auxiliaire relit les faits de chaque sujet : il "
    "fusionne les doublons, remplace les valeurs périmées, signale les contradictions (« à "
    "revoir », sans trancher) et écrit un résumé du sujet. Rien n'est effacé. Sans ce réglage, "
    "seuls les doublons évidents sont fusionnés, sans modèle. Au plus 10 appels par passage.":
        "Once a day at start, the auxiliary model rereads each subject's facts: it merges "
        "duplicates, replaces outdated values, flags contradictions (\"to review\", without "
        "deciding) and writes a summary of the subject. Nothing is erased. Without this "
        "setting, only obvious duplicates are merged, without a model. At most 10 calls per run.",
    "Durée de conservation des conversations (jours)": "Conversation retention (days)",
    "Au démarrage, les tours de conversation plus anciens sont supprimés de la mémoire, sauf les "
    "souvenirs épinglés. Les faits, notes et entrées de MEMORY.md restent. 0 : tout garder.":
        "At start, older conversation turns are removed from memory, except pinned memories. "
        "Facts, notes and MEMORY.md entries stay. 0: keep everything.",
    "Oublier ce qui ne sert plus": "Forget what is no longer used",
    "Un tour de conversation ou une action jamais rappelé ni utilisé depuis longtemps pèse moins "
    "dans le rappel, puis est proposé à l'archivage. Archiver ne supprime rien : le souvenir sort "
    "de la recherche et se restaure dans l'onglet Mémoire. Les souvenirs épinglés, les faits, le "
    "profil, les notes explicites, les médias et les collections ne sont jamais concernés.":
        "A conversation turn or action that has not been recalled or used for a long time weighs "
        "less in recall, then is offered for archiving. Archiving deletes nothing: the memory "
        "leaves search and can be restored in the Memory tab. Pinned memories, facts, the profile, "
        "explicit notes, media and collections are never affected.",
    "Jours sans usage avant que le poids baisse": "Idle days before the weight drops",
    "Au-delà, le poids du souvenir descend progressivement.":
        "Beyond this, the memory's weight decreases gradually.",
    "Jours sans usage avant l'archivage": "Idle days before archiving",
    "Au-delà, le souvenir est proposé à l'archivage (ou archivé, selon le mode).":
        "Beyond this, the memory is offered for archiving (or archived, depending on the mode).",
    "Archivage des souvenirs inutilisés": "Archiving of unused memories",
    "propose : la liste est dans l'onglet Mémoire, vous confirmez ; auto : archivés au "
    "démarrage, restaurables.":
        "propose: the list is in the Memory tab and you confirm; auto: archived at start, "
        "restorable.",
    "Faits tirés des conversations": "Facts from conversations",
    "En fin de conversation, le modèle auxiliaire de Hermes (tâche whoosh_memory_facts) en "
    "extrait les faits durables : préférences, décisions, engagements. Chacun garde ses sources "
    "et ses dates ; une nouvelle valeur remplace l'ancienne sans l'effacer (historique avec "
    "whoosh_facts). Un appel au modèle par conversation.": "At the end of a conversation, "
    "Hermes' auxiliary model (task whoosh_memory_facts) extracts its durable facts: preferences, "
    "decisions, commitments. Each keeps its sources and dates; a new value replaces the old one "
    "without erasing it (history with whoosh_facts). One model call per conversation.",
    "Formes anglaises des mots": "English word forms",
    "auto : quand Hermes est en anglais, une recherche trouve aussi le pluriel et les "
    "conjugaisons d'un mot (refund → refunds, refunded) ; on / off : toujours / jamais. Mesuré : "
    "nettement mieux en anglais, un peu moins bien en français.": "auto: when Hermes is in "
    "English, a search also finds a word's plural and conjugations (refund → refunds, "
    "refunded); on / off: always / never. Measured: clearly better in English, slightly worse "
    "in French.",
    "whoosh-ng 8 ou plus est requis pour les vecteurs":
        "whoosh-ng 8 or later is required for vectors",
    "aucun fournisseur d'embeddings disponible (paquet manquant ou modèle introuvable)":
        "no embedding provider available (missing package or model not found)",
    "le modèle n'a renvoyé aucun vecteur": "the model returned no vector",
    "index sans champ vectoriel (whoosh_modern absent)":
        "index without a vector field (whoosh_modern missing)",
    "Recherche par le sens (embeddings)": "Search by meaning (embeddings)",
    "none : recherche par mots seulement. Sinon, chaque souvenir reçoit un vecteur calculé en "
    "arrière-plan par un modèle local, et la recherche combine mots et sens (hybride) une fois "
    "tous les souvenirs vectorisés. libembedding : léger, conseillé sur ARM et petites machines ; "
    "fastembed : ONNX ; sentence-transformers : PyTorch ; ollama : serveur Ollama. Le paquet du "
    "fournisseur doit être installé dans l'environnement de Hermes ; le modèle est téléchargé au "
    "premier usage.": "none: search by words only. Otherwise each memory gets a vector computed "
    "in the background by a local model, and search combines words and meaning (hybrid) once "
    "every memory has its vector. libembedding: light, recommended on ARM and small machines; "
    "fastembed: ONNX; sentence-transformers: PyTorch; ollama: Ollama server. The provider's "
    "package must be installed in Hermes' environment; the model is downloaded on first use.",
    "Modèle d'embeddings": "Embedding model",
    "Nom du modèle chez le fournisseur. Défaut multilingue (multilingual-e5-small, 384 "
    "dimensions). Changer de modèle relance le calcul de tous les vecteurs ; la recherche reste "
    "par mots pendant ce temps.": "Model name at the provider. Multilingual default "
    "(multilingual-e5-small, 384 dimensions). Changing the model recomputes every vector; search "
    "stays word-based meanwhile.",
    "Seuil de similarité du rappel automatique": "Automatic recall similarity threshold",
    "En recherche hybride, un souvenir sans assez de mots en commun avec la question est quand "
    "même injecté si la similarité de son vecteur atteint ce seuil (0 à 1). 0 : valeur conseillée "
    "pour le modèle (E5 : 0,84 ; BGE : 0,62).": "In hybrid search, a memory without enough words "
    "in common with the question is still injected when its vector similarity reaches this "
    "threshold (0 to 1). 0: recommended value for the model (E5: 0.84; BGE: 0.62).",
    "Seuil de pertinence du rappel automatique": "Automatic recall relevance threshold",
    "Part (0 à 1) des mots de la question, pondérés par leur rareté, qu'un souvenir doit "
    "contenir pour être injecté avant le tour. Évite d'injecter des souvenirs sans rapport pour "
    "un seul mot commun. 0 : aucun seuil. Les outils de recherche de l'agent ne sont pas "
    "filtrés.": "Share (0 to 1) of the question's words, weighted by rarity, that a memory "
    "must contain to be injected before the turn. Avoids injecting unrelated memories over a "
    "single shared word. 0: no threshold. The agent's search tools are not filtered.",
    "Affichage dans le chat": "Chat display",
    "Indicateur de rappel": "Recall indicator",
    "Taille max d'une vidéo (Mo)": "Max video size (MB)",
    "Collections de vidéos : fichier envoyé tel quel au serveur MCP ; au-delà, la vidéo est "
    "écartée (le serveur a sa propre limite).": "Video collections: the file is sent as is to "
    "the MCP server; larger videos are skipped (the server has its own limit).",
    # -- réglages de la mémoire (onglet Réglages de la page) ------------------------------------
    "Indexer chaque tour de conversation.": "Index every conversation turn.",
    "Au démarrage, indexer les entrées de MEMORY.md et USER.md absentes de l'index (écrites avant "
    "le plugin ou à la main).": "At startup, index the MEMORY.md and USER.md entries missing from "
    "the index (written before the plugin or by hand).",
    "Garder dans l'index, comme archive, les entrées retirées de MEMORY.md et USER.md "
    "(condensation, remplacement) au lieu de les effacer.": "Keep entries removed from MEMORY.md "
    "and USER.md (consolidation, replacement) in the index as an archive instead of deleting them.",
    "Poids des entrées archivées au rappel automatique (1 : comme les autres souvenirs).":
    "Weight of archived entries in automatic recall (1: same as other memories).",
    "Afficher dans le chat la ligne « whoosh-memory — recalled N memories » quand des souvenirs "
    "sont injectés. Le rappel a lieu dans tous les cas.": "Show the \"whoosh-memory — recalled N "
    "memories\" line in the chat when memories are injected. Recall happens either way.",
    "Nombre de souvenirs injectés avant chaque tour.": "Number of memories injected before each "
    "turn.",
    "Budget de caractères du contexte injecté.": "Character budget of the injected context.",
    "compact : descriptions courtes et outils selon le contexte (≈ 45 % de tokens en moins à "
    "chaque tour) ; full : tout, descriptions longues.": "compact: short descriptions and tools "
    "matched to the context (≈ 45 % fewer tokens per turn); full: everything, long "
    "descriptions.",
    "Outils de diagnostic (test vision, liste MCP, réindexation) : auto = sessions locales "
    "seulement ; always ; never.": "Diagnostic tools (vision test, MCP list, reindexing): auto = "
    "local sessions only; always; never.",
    "auto : si le plugin codemode est activé, les outils de recherche whoosh-memory lui sont "
    "ajoutés (extra_tools) ; off : ne rien toucher.": "auto: if the codemode plugin is enabled, "
    "whoosh-memory's search tools are added to it (extra_tools); off: change nothing.",
    "Indexer le contenu des skills (outil whoosh_skill_search).": "Index the content of skills "
    "(whoosh_skill_search tool).",
    "Taille maximale d'un fichier annexe de skill indexé (Ko).": "Maximum size of an indexed "
    "skill attachment (KB).",
    "auto : en groupe, seuls les souvenirs de ce groupe ; en privé, un non-admin ne voit que les "
    "siens. all : aucune restriction.": "auto: in a group, only that group's memories; in a "
    "private chat, a non-admin only sees their own. all: no restriction.",
    "ID des utilisateurs admin (ex. ID Telegram), séparés par , ": "Admin user IDs (e.g. "
    "Telegram IDs), separated by , ",
    "Plateformes considérées comme admin (sessions locales).": "Platforms treated as admin "
    "(local sessions).",
    "Budget du rappel automatique (caractères)": "Automatic recall budget (characters)",
    "Budget du rappel des collections marquées recall.": "Recall budget of collections marked "
    "recall.",
    # -- réglages des collections ------------------------------------------------------------
    "Contextes d'agent autorisés à gérer les collections": "Agent contexts allowed to manage "
    "collections",
    "Contextes d'agent qui gèrent les collections (hors suppression). Ajouter subagent pour que "
    "les agents délégués le puissent aussi.": "Agent contexts that manage collections (except "
    "deletion). Add subagent so delegated agents can too.",
    "Dossiers indexables (en plus de HERMES_HOME)": "Indexable folders (besides HERMES_HOME)",
    "Dossiers indexables en plus de HERMES_HOME. Choisis-les avec « Parcourir… ».": "Indexable "
    "folders besides HERMES_HOME. Pick them with “Browse…”.",
    "Modèles listés par le serveur (GET /models).": "Models listed by the server (GET /models).",
    "Plateformes admin": "Admin platforms",
    "Nombre maximal de fichiers par collection": "Maximum number of files per collection",
    "Taille maximale d'un fichier (Mo)": "Maximum file size (MB)",
    "Images décrites au plus par passage": "Images described per run, at most",
    "Collections de photos : images décrites au plus par passage.": "Photo collections: images "
    "described per run, at most.",
    "Langue des descriptions": "Description language",
    "Langue dans laquelle le modèle de vision remplit les champs des photos. auto : celle de "
    "Hermes (français ou anglais) ; sinon une langue. Ne change pas les descriptions déjà en "
    "cache.": "Language in which the vision model fills the photo fields. auto: Hermes' language "
    "(French or English); otherwise a language. Descriptions already cached are not changed.",
    # -- réglages du modèle de vision ---------------------------------------------------------
    "Modèle de vision": "Vision model",
    "Modèle qui décrit les photos des collections. Hermes : le modèle vision configuré dans "
    "Hermes ; serveur MCP : un outil de description d'image (ex. moondream) ; API compatible "
    "OpenAI : Ollama, LM Studio, vLLM…": "Model that describes the collections' photos. Hermes: "
    "the vision model configured in Hermes; MCP server: an image description tool (e.g. "
    "moondream); OpenAI-compatible API: Ollama, LM Studio, vLLM…",
    "Aucun (photos non décrites)": "None (photos not described)",
    "Modèle vision de Hermes": "Hermes vision model",
    "Serveur MCP": "MCP server",
    "API compatible OpenAI": "OpenAI-compatible API",
    "Un serveur déjà déclaré dans Hermes (mcp_servers), HTTP ou stdio : sa connexion et son "
    "authentification sont reprises, rien à ressaisir. « Saisie manuelle » pour un serveur HTTP "
    "que Hermes ne connaît pas.": "A server already declared in Hermes (mcp_servers), HTTP or "
    "stdio: its connection and authentication are reused, nothing to enter again. \"Manual "
    "entry\" for an HTTP server Hermes does not know.",
    "Saisie manuelle": "Manual entry",
    "URL du serveur MCP": "MCP server URL",
    "Transport MCP": "MCP transport",
    "SSE": "SSE",
    "Streamable HTTP": "Streamable HTTP",
    "URL de l'API": "API URL",
    "Modèle": "Model",
    "Authentification": "Authentication",
    "Aucune": "None",
    "Jeton (Authorization: Bearer)": "Token (Authorization: Bearer)",
    "Clé dans un en-tête": "Key in a header",
    "Utilisateur et mot de passe": "Username and password",
    "Nom de l'en-tête": "Header name",
    "Utilisateur": "Username",
    "Jeton, clé ou mot de passe": "Token, key or password",
    "Rangé dans le .env du profil (WHOOSH_MEMORY_VISION_TOKEN), jamais affiché.": "Stored in the "
    "profile's .env (WHOOSH_MEMORY_VISION_TOKEN), never shown.",
    "Outil MCP": "MCP tool",
    "Nom de l'outil du serveur qui décrit une image.": "Name of the server tool that describes an "
    "image.",
    "Argument image de l'outil": "Tool's image argument",
    "Vide : détection automatique (image, image_url, image_base64, path…).": "Empty: automatic "
    "detection (image, image_url, image_base64, path…).",
    "Format de l'image": "Image format",
    "Ce que l'outil attend dans l'argument image.": "What the tool expects in the image argument.",
    "Base64": "Base64",
    "Data URL (data:image/…;base64,…)": "Data URL (data:image/…;base64,…)",
    "Chemin du fichier vu par le serveur": "File path as seen by the server",
    "URL de l'image": "Image URL",
    "Correspondance de chemins": "Path mapping",
    "Chemin local=chemin vu par le serveur, si les photos y sont montées ailleurs.": "Local "
    "path=path seen by the server, if the photos are mounted elsewhere there.",
    "URL de base des images": "Base URL of the images",
    "Argument consigne de l'outil": "Tool's instruction argument",
    "Argument schéma de l'outil": "Tool's schema argument",
    "Inclure les skills du dossier de travail": "Include the working folder's skills",
    "Comme Hermes : quand le dossier de travail de la conversation est dans un dépôt git listé "
    "dans skills.trusted_project_dirs, ses skills (.hermes/skills, .agents/skills) sont cherchés "
    "aussi, dans un index à part.": "As in Hermes: when the conversation's working folder is in a "
    "git repository listed in skills.trusted_project_dirs, its skills (.hermes/skills, "
    ".agents/skills) are searched too, in a separate index.",
    "Images sensibles dans le dashboard": "Sensitive images in the dashboard",
    "blur : floutées, un clic les montre ; hide : pas affichées du tout ; show : affichées "
    "normalement. Une image est sensible quand ses valeurs correspondent à la règle ci-dessous.":
    "blur: blurred, one click shows them; hide: not shown at all; show: shown normally. An image "
    "is sensitive when its values match the rule below.",
    "Règle des images sensibles": "Sensitive image rule",
    "champ: valeurs, séparées par des virgules ; plusieurs champs séparés par « ; ». Exemple : "
    "niveau: nsfw, sensuel. Une image qui a l'une de ces valeurs est sensible.": "field: values, "
    "separated by commas; several fields separated by \";\". Example: niveau: nsfw, sensuel. An "
    "image with one of these values is sensitive.",
    "Notes en cours de travail": "Notes while working",
    "Pendant que l'agent travaille (à chaque nouvelle demande, puis toutes les 5 actions ou après "
    "un outil en échec), une recherche tourne en arrière-plan ; un souvenir pertinent et nouveau "
    "est ajouté au résultat de l'outil suivant, cité avec son id. L'agent dit s'il a servi. Sans "
    "appel à un modèle.": "While the agent works (at each new request, then every 5 actions or "
    "after a failed tool), a search runs in the background; a relevant new memory is added to "
    "the next tool result, quoted with its id. The agent says whether it helped. No model call.",
    "Notes au plus par tour": "Maximum notes per turn",
    "Nombre maximal de notes ajoutées pendant un même tour.": "Maximum number of notes added "
    "during one turn.",
    "Comprendre les dates dans les recherches": "Understand dates in searches",
    "« hier », « la semaine dernière », « il y a 3 jours » : la recherche regarde d'abord cette "
    "période, puis partout si rien n'y est trouvé.": "\"yesterday\", \"last week\", \"3 days "
    "ago\": the search looks in that period first, then everywhere if nothing is found.",
    "Masquer les secrets des documents indexés": "Mask secrets in indexed documents",
    "Clés d'API, jetons, mots de passe et clés privées trouvés dans les fichiers d'une collection "
    "sont remplacés par [secret masqué] avant l'indexation. Hermes masque déjà ceux des "
    "conversations.": "API keys, tokens, passwords and private keys found in a collection's "
    "files are replaced with [secret masqué] before indexing. Hermes already masks those of "
    "conversations.",
    "id est obligatoire": "id is required",
    "Mode du rappel automatique": "Automatic recall mode",
    "Poids des sources du rappel unifié": "Source weights of the unified recall",
    "blocks : un bloc par source (souvenirs, veille, collections), chacun avec son budget ; "
    "unified : une seule recherche sur toutes les sources, fusionnée et classée ensemble, dans un "
    "seul bloc au budget prefetch_max_chars (ajoute l'outil whoosh_recall).": "blocks: one block "
    "per source (memories, research, collections), each with its own budget; unified: one search "
    "over all sources, merged and ranked together, in a single block with the prefetch_max_chars "
    "budget (adds the whoosh_recall tool).",
    "source: poids, séparés par des virgules. Sources : memory, veille (toutes les collections de "
    "veille), collections (les autres) ou le nom d'une collection. 0 retire la source.": "source: "
    "weight, separated by commas. Sources: memory, veille (all research collections), "
    "collections (the others) or a collection name. 0 removes the source.",
    "Synonymes dans les recherches": "Synonyms in searches",
    "synonyms (conseillé) : une recherche trouve aussi les synonymes des dictionnaires fournis, "
    "de synonyms.yaml du profil et de la collection, avec un poids plus faible ; synonyms+prf : "
    "en plus, des mots des meilleurs résultats (outils seulement, jamais au rappel automatique) ; "
    "off : mots exacts.": "synonyms (recommended): a search also finds synonyms from the bundled "
    "dictionaries, the profile's synonyms.yaml and the collection, with a lower weight; "
    "synonyms+prf: also words from the best results (tools only, never in automatic recall); "
    "off: exact words.",
    "Rappeler aussi la conversation en cours": "Also recall the current conversation",
    "Rappeler les messages des autres agents": "Recall messages from other agents",
    "Désactivé (conseillé) : dans un groupe, les messages écrits par d'autres bots restent "
    "cherchables (whoosh_search, marqués author_is_bot) mais ne sont pas injectés avant chaque "
    "tour, pour que l'agent ne les prenne pas pour les siens.": "Off (recommended): in a group, "
    "messages written by other bots stay searchable (whoosh_search, flagged author_is_bot) but "
    "are not injected before each turn, so the agent does not take them for its own.",
    "Désactivé (conseillé) : le rappel automatique ignore les échanges de la conversation en "
    "cours, déjà sous les yeux de l'agent ; les réinjecter le pousse à les répéter.": "Off "
    "(recommended): automatic recall skips the exchanges of the current conversation, which the "
    "agent already sees; injecting them again makes it repeat them.",
    "Partager les modèles de schéma entre les agents": "Share schema templates between agents",
    "Désactivé : les modèles enregistrés restent propres à cet agent. Activé : un admin peut "
    "aussi enregistrer des modèles communs à tous les agents de l'installation, visibles par ceux "
    "qui ont activé ce réglage.": "Off: saved templates stay specific to this agent. On: an admin "
    "can also save templates common to every agent of the installation, visible to those that "
    "turned this setting on.",
    "Paramètre qui reçoit le schéma JSON des champs attendus quand une collection de photos est "
    "décrite (ex. schema, json_schema). Vide : détecté parmi les paramètres de l'outil ; none : "
    "jamais envoyé. Si l'outil demande aussi un mode JSON, ajoute-le dans les arguments fixes "
    "(ex. {\"format\": \"json\"}).": "Parameter that receives the JSON schema of the expected "
    "fields when a photo collection is described (e.g. schema, json_schema). Empty: detected "
    "among the tool's parameters; none: never sent. If the tool also needs a JSON mode, add it "
    "to the fixed arguments (e.g. {\"format\": \"json\"}).",
    "Pour une collection de photos, le schéma des champs est envoyé (json_schema) ; si le serveur "
    "le refuse, simple réponse JSON (json_object).": "For a photo collection, the fields' schema "
    "is sent (json_schema); if the server refuses it, a plain JSON answer (json_object).",
    "Nom du paramètre qui reçoit la consigne (ex. question, prompt). Vide si l'outil n'en prend "
    "pas : aucune consigne n'est alors envoyée.": "Name of the parameter that receives the "
    "instructions (e.g. question, prompt). Empty if the tool takes none: no instructions are "
    "sent then.",
    "Consigne par défaut": "Default instructions",
    "Texte envoyé pour décrire une image (vide : consigne intégrée). Une collection de photos "
    "peut avoir sa propre consigne.": "Text sent to describe an image (empty: built-in "
    "instructions). A photo collection can have its own instructions.",
    "Arguments fixes (JSON)": "Fixed arguments (JSON)",
    "Options passées telles quelles à l'outil MCP à chaque appel (ex. longueur de la réponse). "
    "Ce n'est pas le format de la description : les champs attendus se définissent dans chaque "
    "collection de photos (« Champs à remplir pour chaque photo »).":
    "Options passed as-is to the MCP tool on every call (e.g. answer length). This is not the "
    "description format: the expected fields are defined in each photo collection (\"Fields to "
    "fill for each photo\").",
    "Demander une réponse JSON (response_format)": "Ask for a JSON answer (response_format)",
    "Délai max par image (s)": "Timeout per image (s)",
    # -- fiche de veille ----------------------------------------------------------------------
    "texte": "text",
    "liste": "list",
    "mots-clés": "keywords",
    "date": "date",
    "nombre": "number",
    "agent": "agent",
    "automatique": "automatic",
    "Adresse de la source, normalisée (sans utm_*, fbclid ni www.) : une seule fiche par URL.":
    "Source address, normalized (without utm_*, fbclid or www.): one entry per URL.",
    "Titre de la source.": "Source title.",
    "Chemin du fichier (ou clé d'une note).": "File path (or a note's key).",
    "Nom du fichier, ou titre de la note.": "File name, or the note's title.",
    "Texte extrait, découpé en morceaux.": "Extracted text, split into chunks.",
    "Tags d'une note déposée par l'agent.": "Tags of a note added by the agent.",
    "Chemin de l'image.": "Image path.",
    "Nom du fichier, cherchable.": "File name, searchable.",
    "Date de modification du fichier.": "File modification date.",
    "Titre de la fiche.": "Entry title.",
    "Texte libre (facultatif).": "Free text (optional).",
    "Tags libres (facultatif).": "Free tags (optional).",
    "Clé stable : renvoyer la même clé remplace la fiche.": "Stable key: sending the same key "
    "replaces the entry.",
    "Résumé de 2 à 5 phrases écrit par l'agent avec ses mots.": "2 to 5 sentence summary written "
    "by the agent in its own words.",
    "Points clés, un par ligne (facultatif).": "Key points, one per line (optional).",
    "Thèmes courts, fusionnés quand la source est revue ; filtrables.": "Short topics, merged "
    "when the source is seen again; filterable.",
    "Date de publication si l'agent la connaît (sinon la fraîcheur se calcule sur la dernière "
    "collecte).": "Publication date if the agent knows it (otherwise freshness is computed from "
    "the last collection).",
    "Langue de la source (ex. fr, en ; facultatif).": "Source language (e.g. fr, en; optional).",
    "Première collecte.": "First collected.",
    "Dernière collecte : sert à la purge.": "Last collected: used for purging.",
    "Nombre de fois où la source a été revue : indice de tendance.": "Number of times the source "
    "was seen again: a trend indicator.",
    "Contexte de l'agent qui l'a enregistrée (ex. cron).": "Context of the agent that saved it "
    "(e.g. cron).",
    # -- serveurs MCP non utilisables ---------------------------------------------------------
    "ni url ni command": "neither url nor command",
    "désactivé dans Hermes": "disabled in Hermes",
    # -- messages de la page -----------------------------------------------------------------
    "Appliqué aux scans lancés depuis l'onglet ; l'agent les prend à sa prochaine session.":
    "Applied to scans started from this page; the agent picks them up in its next session.",
    "un passage est déjà en cours": "a run is already in progress",
    "l'index des skills est désactivé (réglage skills_index)": "the skills index is disabled "
    "(skills_index setting)",
    "dossier introuvable": "folder not found",
    "query est obligatoire": "query is required",
    "image protégée par Hermes": "image protected by Hermes",
    "chemin protégé par Hermes : {0} ({1})": "path protected by Hermes: {0} ({1})",
    "serveur MCP injoignable : {0}": "MCP server unreachable: {0}",
    "image introuvable": "image not found",
    "lecture impossible : {0}": "cannot read: {0}",
    "chemin hors des racines autorisées (réglage collections_allowed_roots)": "path outside the "
    "allowed roots (collections_allowed_roots setting)",
    "codemode n'est pas activé": "codemode is not enabled",
    "redémarrer Hermes": "restart Hermes",
    "values et secrets sont des objets, clear_secrets une liste": "values and secrets are "
    "objects, clear_secrets is a list",
    "réglage(s) inconnu(s) : {0}": "unknown setting(s): {0}",
    "{0} est un secret : le passer dans secrets": "{0} is a secret: pass it in secrets",
    "{0} n'est pas un secret": "{0} is not a secret",
    "{0} : hors des bornes [{1}, {2}]": "{0}: out of bounds [{1}, {2}]",
    "{0} : valeur invalide {1}": "{0}: invalid value {1}",
    "{0} : valeur hors liste ({1})": "{0}: value not in the list ({1})",
    "photo_schema est obligatoire pour une collection de photos": "photo_schema is required for "
    "a photo collection",
    "confirmation requise : confirm doit être égal au nom": "confirmation required: confirm must "
    "equal the name",
    "settings doit être un objet": "settings must be an object",
    "réglage(s) de veille inconnu(s) : {0}": "unknown research setting(s): {0}",
    "prompt_mode inconnu : {0} ({1})": "unknown prompt_mode: {0} ({1})",
    "photo_schema invalide : {0}": "invalid photo_schema: {0}",
    "{0} : valeur(s) {1} hors liste ({2})": "{0}: value(s) {1} not in the list ({2})",
    "collection '{0}' inconnue (existantes : {1})": "unknown collection '{0}' (existing: {1})",
    "aucune": "none",
    "chemin vide": "empty path",
    "chemin hors des racines autorisées : {0} (autorisées : {1} ; réglage "
    "collections_allowed_roots)": "path outside the allowed roots: {0} (allowed: {1}; "
    "collections_allowed_roots setting)",
    "chemin introuvable : {0}": "path not found: {0}",
    "test réservé aux collections de photos": "testing is only for photo collections",
    "réservé aux collections de photos": "only for photo collections",
    "le modèle de vision a échoué : {0}": "the vision model failed: {0}",
    "élément introuvable : {0}": "item not found: {0}",
    "{0} : champ inconnu {1}": "{0}: unknown field {1}",
    "{0} n'est pas une collection de photos": "{0} is not a photo collection",
    "aucun backend vision configuré": "no vision backend configured",
    "kind inconnu : {0} (files, photos, veille)": "unknown kind: {0} (files, photos, veille)",
    "nom invalide : 2 à 40 caractères, minuscules, chiffres, '-' ou '_'": "invalid name: 2 to 40 "
    "characters, lowercase letters, digits, '-' or '_'",
    "nom réservé : {0}": "reserved name: {0}",
    "description obligatoire (elle dit à l'agent quand chercher ici)": "description required "
    "(it tells the agent when to search here)",
    "la collection '{0}' existe déjà (utiliser action=update)": "collection '{0}' already exists "
    "(use action=update)",
    "la collection '{0}' existe déjà": "collection '{0}' already exists",
    "une collection de veille n'a pas de dossier source (alimentée par whoosh_veille_add)":
    "a research collection has no source folder (it is filled by whoosh_veille_add)",
    "une collection de veille n'a pas de dossier source": "a research collection has no source "
    "folder",
    "prompt ne s'applique qu'à une collection de photos": "prompt only applies to a photo "
    "collection",
    "settings ne s'applique qu'à une collection de veille": "settings only applies to a research "
    "collection",
    "photo_schema ne s'applique qu'à une collection de photos": "photo_schema only applies to a "
    "photo collection",
    "changement de type refusé pour : {0} (créer un nouveau champ, ou recréer la collection)":
    "type change refused for: {0} (create a new field, or recreate the collection)",
    "{0} n'est pas une collection de veille": "{0} is not a research collection",
    "backend vision inutilisable : {0}": "vision backend unusable: {0}",
    "aucun backend vision configuré (vision_backend = none) : seules les descriptions déjà en "
    "cache sont indexées": "no vision backend configured (vision_backend = none): only "
    "descriptions already cached are indexed",
    "l'outil MCP ne reçoit pas de consigne (vision_mcp_prompt_arg vide) : seul le champ "
    "« description… » sera rempli": "the MCP tool receives no instructions (vision_mcp_prompt_arg "
    "is empty): only the \"description…\" field will be filled",
    "vision_mcp_extra_args n'est pas du JSON valide": "vision_mcp_extra_args is not valid JSON",
    "vision_mcp_extra_args doit être un objet JSON": "vision_mcp_extra_args must be a JSON object",
    # -- code mode ----------------------------------------------------------------------------
    "codemode est activé dans la configuration mais pas encore chargé par la passerelle : "
    "redémarrer Hermes (hermes gateway restart) pour connecter les outils whoosh-memory.":
    "codemode is enabled in the configuration but not loaded by the gateway yet: restart Hermes "
    "(hermes gateway restart) to connect the whoosh-memory tools.",
    "Le plugin codemode permet à l'agent d'écrire un court script qui enchaîne les appels "
    "d'outils (MCP, recherches whoosh-memory, veille) et ne renvoie que le résultat : une "
    "dizaine d'appels coûtent un seul tour, et les gros résultats intermédiaires n'entrent pas "
    "dans le contexte. Il est installé mais désactivé : hermes plugins enable codemode.":
    "The codemode plugin lets the agent write a short script that chains tool calls (MCP, "
    "whoosh-memory searches, research) and returns only the result: about ten calls cost a "
    "single turn, and large intermediate results stay out of the context. It is installed but "
    "disabled: hermes plugins enable codemode.",
    "Le plugin codemode permet à l'agent d'écrire un court script qui enchaîne les appels "
    "d'outils (MCP, recherches whoosh-memory, veille) et ne renvoie que le résultat : une "
    "dizaine d'appels coûtent un seul tour, et les gros résultats intermédiaires n'entrent pas "
    "dans le contexte. Installation : {0}, puis redémarrer Hermes.":
    "The codemode plugin lets the agent write a short script that chains tool calls (MCP, "
    "whoosh-memory searches, research) and returns only the result: about ten calls cost a "
    "single turn, and large intermediate results stay out of the context. To install: {0}, "
    "then restart Hermes.",
    "Ajouter à la main dans plugins.entries.codemode.settings.extra_tools : {0}": "Add by hand to "
    "plugins.entries.codemode.settings.extra_tools: {0}",
}
