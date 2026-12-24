"""Corpus français des mesures : traduction du corpus d'ATLAS Memory (MIT License, Copyright (c)
2026 ATLAS contributors, https://github.com/MrAryavart/atlas-memory, scripts/atlas-bench.py).

Traduit sans voir les dictionnaires de synonymes du plugin, pour ne pas avantager la recherche :
les paraphrases ne partagent presque aucun mot avec le fait, comme dans l'original.
``GOLD`` : (fait, requête lexicale, paraphrase).
"""

from __future__ import annotations

import random

GOLD = [
    (
        "Le pipeline de déploiement s'exécute chaque mardi et vendredi à 03h00 UTC.",
        "planning du pipeline de déploiement",
        "quand les nouvelles versions sortent-elles",
    ),
    (
        "L'offre entreprise d'Acme coûte 499 $ par mois avec un nombre d'utilisateurs illimité.",
        "coût de l'offre entreprise",
        "que paient les gros clients",
    ),
    (
        "L'équipe d'assistance répond aux tickets en moins de quatre heures ouvrées.",
        "délai de réponse aux tickets d'assistance",
        "en combien de temps obtient-on un retour du service d'aide",
    ),
    (
        "Les factures sont émises le premier jour ouvré de chaque mois.",
        "date d'émission des factures",
        "quand les clients sont-ils débités",
    ),
    (
        "La base de données de préproduction est réinitialisée chaque dimanche soir.",
        "réinitialisation de la base de préproduction",
        "à quelle fréquence les informations de test sont-elles effacées",
    ),
    (
        "Les remboursements sont effectués sur le moyen de paiement d'origine sous dix jours.",
        "délai de traitement des remboursements",
        "combien de temps faut-il pour récupérer son argent",
    ),
    (
        "L'application mobile prend en charge le mode hors ligne pendant 72 heures maximum.",
        "limite du mode hors ligne",
        "le logiciel sur téléphone peut-il fonctionner sans internet",
    ),
    (
        "Les limites de débit de l'API sont de 600 requêtes par minute et par clé.",
        "limite de débit des requêtes API",
        "combien d'appels un programme peut-il faire rapidement",
    ),
    (
        "Les sauvegardes sont chiffrées en AES-256 et stockées dans deux régions.",
        "chiffrement des sauvegardes et régions",
        "où sont gardées les copies et comment sont-elles protégées",
    ),
    (
        "L'appel d'accueil dure 45 minutes et porte sur la configuration de l'espace de travail.",
        "durée de l'appel d'accueil",
        "que se passe-t-il lors de la première séance de formation",
    ),
    (
        "Les cartes de stationnement au bureau coûtent 30 $ par trimestre au personnel.",
        "prix de la carte de stationnement",
        "combien les salariés paient-ils pour se garer",
    ),
    (
        "Le tableau de bord analytique s'actualise toutes les 15 minutes.",
        "intervalle d'actualisation du tableau de bord",
        "les graphiques sont-ils récents",
    ),
    (
        "Les nouvelles fonctionnalités sont d'abord livrées derrière un indicateur bêta "
        "pendant deux semaines.",
        "déploiement avec indicateur bêta",
        "les mises à jour arrivent-elles chez tout le monde en même temps",
    ),
    (
        "Le CRM synchronise les contacts chaque nuit à minuit, heure locale.",
        "heure de synchronisation des contacts du CRM",
        "quand le carnet d'adresses est-il mis à jour",
    ),
    (
        "Les sessions de formation sont enregistrées et disponibles pendant 90 jours.",
        "conservation des enregistrements de formation",
        "combien de temps peut-on revoir les cours",
    ),
    (
        "Chaque responsable de compte ne gère pas plus de 40 clients.",
        "charge de portefeuille des responsables de compte",
        "de combien d'acheteurs chaque commercial s'occupe-t-il",
    ),
    (
        "Les anomalies signalées comme critiques sont corrigées sous 24 heures.",
        "délai de correction des anomalies critiques",
        "à quelle vitesse les défauts graves sont-ils réparés",
    ),
    (
        "La fête de fin d'année de l'entreprise a lieu le deuxième vendredi de décembre.",
        "date de la fête de fin d'année",
        "quand se tient la célébration hivernale",
    ),
    (
        "Les audits de sécurité ont lieu tous les ans en mars.",
        "calendrier des audits de sécurité",
        "à quelle fréquence les systèmes sont-ils contrôlés pour éviter les dangers",
    ),
    (
        "Le bureau de Londres a déménagé au 14 Finsbury Square en 2025.",
        "adresse du bureau de Londres",
        "où se trouve la filiale britannique",
    ),
]

ID_GOLD = [
    ("Le ticket NET-4471 est attribué à l'équipe de facturation.", "NET-4471"),
    ("La commande PO-20931 est expédiée depuis le dépôt est.", "PO-20931"),
    ("Le modèle XR-550 a remplacé l'ancien capteur XR-400.", "XR-550"),
    ("Le bogue 88213 a été corrigé dans la version 4.2.0.", "88213"),
    ("Le compte client 5512-Z a été migré vers le nouveau système de facturation.", "5512-Z"),
    ("Le contrat C-2024-118 est renouvelé en juin.", "C-2024-118"),
    ("La salle B-212 est réservée à la formation le lundi.", "B-212"),
    ("La pièce de référence 90871 n'est plus fabriquée.", "90871"),
    ("Le nœud serveur eu-west-3 assure le basculement.", "eu-west-3"),
    ("La politique HR-07 couvre les indemnités de télétravail.", "HR-07"),
]

NOUNS = [
    "l'inventaire",
    "l'entrepôt",
    "l'expédition",
    "le catalogue",
    "le fournisseur",
    "la facture",
    "le vendeur",
    "l'installation",
    "la flotte",
    "le portail",
    "la boîte à outils",
    "le module",
    "le pipeline",
    "la file",
    "le registre",
    "le planning",
    "le calendrier",
    "le ticket",
    "le rapport",
    "l'archive",
]
VERBS = [
    "suit",
    "stocke",
    "reproduit",
    "organise",
    "valide",
    "résume",
    "signale",
    "publie",
    "exporte",
    "importe",
    "étiquette",
    "archive",
    "met en attente",
    "vide",
]
THINGS = [
    "synthèses mensuelles",
    "totaux trimestriels",
    "registres annuels",
    "notes de brouillon",
    "journaux de relance",
    "lots triés",
    "copies propres",
    "signalements de relecture",
    "exports bruts",
    "fiches fusionnées",
    "entrées périmées",
    "pistes d'audit",
]
PLACES = [
    "la région nord",
    "le dépôt est",
    "le pôle central",
    "la cour sud",
    "l'annexe ouest",
    "le deuxième étage",
    "le campus principal",
    "le cluster distant",
]

IRRELEVANT = [
    "quelle est la capitale d'un pays de l'hémisphère sud",
    "explique comment fonctionne le compresseur d'un réfrigérateur",
    "qui a gagné le match de football le week-end dernier",
    "écris un court poème sur les feuilles d'automne",
    "comment convertit-on des kilogrammes en livres",
    "à quelle heure le soleil se lève-t-il en montagne",
    "décris le cycle de l'eau en trois phrases",
    "comment fonctionne le levier de vitesses d'un vélo",
    "quelles sont les règles du roque aux échecs",
    "donne-moi une recette de soupe de légumes",
    "quelle est la profondeur de la fosse océanique la plus profonde",
    "pourquoi les étoiles scintillent-elles la nuit",
    "quelle est la température d'ébullition de l'eau en altitude",
    "comment les oiseaux migrent-ils d'un continent à l'autre",
    "qu'est-ce qui provoque la formation d'un arc-en-ciel après la pluie",
    "comment le papier est-il recyclé dans une usine",
    "quelle est l'histoire de la presse à imprimer",
    "quel est le lien entre les marées et la lune",
    "qu'est-ce que la photosynthèse, en termes simples",
    "comment un pont suspendu supporte-t-il le poids",
]


def distractors(n: int = 300, seed: int = 7):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        nom = rng.choice(NOUNS)
        out.append(
            f"{nom[0].upper()}{nom[1:]} {rng.choice(VERBS)} les {rng.choice(THINGS)} "
            f"pour {rng.choice(PLACES)} et les conserve {rng.randint(2, 200)} jours."
        )
    return out
