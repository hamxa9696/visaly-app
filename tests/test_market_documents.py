import copy
import os
import tempfile
import unittest
from pathlib import Path

from ja.inputs import compile_profile, read_job, read_object
from ja.models import build_letter, build_models
from ja.render import html_text, publish

FIXTURE = Path(__file__).parent / "fixtures"


class MarketDocumentTests(unittest.TestCase):
    def setUp(self):
        raw = read_object(FIXTURE / "profile.json")
        raw["personal"] = {
            "date_of_birth": "1990-01-01",
            "nationality": "Canadian",
            "work_permit": "Requires work authorization",
        }
        raw["privacy_consent"] = True
        raw["languages"]["fr"] = "B2"
        raw["role_paragraphs"] = {
            "EV-ROLE-001": {
                "text": "Analysed the intake process, developed shared dashboard reporting and documented reconciliation rules.",
                "evidence_ids": ["EV-ACH-001", "EV-ACH-002", "EV-ACH-003"],
            }
        }
        for item in raw["evidence"]:
            if item["type"] == "achievement":
                item["variants"].update(
                    swiss_task=item["variants"]["understated"],
                    quebec_duties=item["variants"]["understated"],
                )
        raw["translations"] = {
            "fr": {
                "positionings": [
                    {
                        "id": "POS-OPS",
                        "titles": ["Analyste des opérations"],
                        "summaries": [
                            {
                                "id": "FR-1",
                                "text": "Analyste des opérations, spécialisés en SQL, cartographie, tableaux de bord, analyse et rapprochement. Réduction du délai de 24% et résolution de 37 écarts.",
                                "evidence_ids": ["EV-ACH-001", "EV-ACH-002", "EV-ACH-003"],
                            }
                        ],
                    }
                ],
                "evidence": {
                    "EV-ACH-001": {
                        "skills": ["cartographie", "intégration", "tableaux de bord"],
                        "variants": {
                            "quebec_duties": "Cartographier le processus et réduire de 24% le délai de traitement."
                        },
                    },
                    "EV-ACH-002": {
                        "skills": ["SQL", "tableaux de bord"],
                        "variants": {
                            "quebec_duties": "Consolider les rapports SQL pour 8 équipes."
                        },
                    },
                    "EV-ACH-003": {
                        "skills": ["analyse", "rapprochement"],
                        "variants": {
                            "quebec_duties": "Documenter les règles et résoudre 37 écarts de rapprochement."
                        },
                    },
                },
                "role_paragraphs": {
                    "EV-ROLE-001": {
                        "text": "Cartographier les étapes d’intégration, produire les tableaux de bord et documenter les règles de rapprochement avec les équipes.",
                        "evidence_ids": ["EV-ACH-001", "EV-ACH-002", "EV-ACH-003"],
                    }
                },
            }
        }
        self.profile = compile_profile(raw, (FIXTURE / "sources").resolve())[0]
        self.base = read_object(FIXTURE / "job-uk.json")

    def test_six_added_layouts_use_the_correct_sections_and_safety_fields(self):
        for country, city, language, accepts_english, market, layout in (
            ("CA", "Montréal", "fr", False, "quebec", "cv-quebec"),
            ("CH", "Zürich", "en", False, "switzerland_de", "cv-swiss"),
            ("CH", "Geneva", "en", False, "switzerland_fr", "cv-swiss"),
            ("CH", "Lugano", "en", False, "switzerland_it", "cv-swiss"),
            ("IT", "Rome", "en", False, "italy", "cv-understated"),
            ("FR", "Paris", "en", False, "france", "cv-france"),
        ):
            with self.subTest(market=market):
                job = {
                    **self.base,
                    "country": country,
                    "city": city,
                    "region": "",
                    "language": language,
                    "accepts_english": accepts_english,
                }
                if market == "quebec":
                    job.update(
                        title="Analyste des opérations",
                        requirements=[
                            "SQL",
                            "cartographie",
                            "tableaux de bord",
                            "analyse",
                            "rapprochement",
                            "intégration",
                        ],
                    )
                model, brief = build_models(self.profile, read_job(job))
                cv = model["cv"]
                self.assertEqual((market, layout), (cv["market"], cv["layout"]))
                joined = " ".join(block["text"] for block in cv["blocks"])
                self.assertEqual(layout == "cv-swiss", "1990-01-01" in joined)
                self.assertNotIn("1990-01-01", str(brief))
                self.assertEqual(market == "italy", "Autorizzo il trattamento" in joined)
                if market == "quebec":
                    self.assertIn("Objectif de carrière", joined)
                    self.assertIn("Cartographier", joined)

    def test_pdf_markup_keeps_hyphenated_words_and_contact_urls_intact(self):
        rendered = html_text("Lahore · linkedin.com/in/example-long-profile · follow-up & closing")
        self.assertIn(
            '<span class="unbroken">linkedin.com/in/example-long-profile</span>', rendered
        )
        self.assertIn('<span class="unbroken">follow-up</span> &amp; closing', rendered)

    def test_locale_requires_an_approved_pack_independently_of_fluency(self):
        profile = copy.deepcopy(self.profile)
        profile.pop("translations")
        job = read_job(
            {**self.base, "country": "FR", "region": "", "city": "Paris", "language": "fr"}
        )
        with self.assertRaisesRegex(ValueError, "CV_LOCALE_EVIDENCE"):
            build_models(profile, job)

    @unittest.skipUnless(os.environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER for PDF/DOCX tests")
    def test_french_render_with_accents_and_enclosure(self):
        job = read_job(
            {
                **self.base,
                "country": "CA",
                "region": "QC",
                "city": "Montréal",
                "language": "fr",
                "reference": None,
                "title": "Analyste des opérations",
                "requirements": [
                    "SQL",
                    "cartographie",
                    "tableaux de bord",
                    "analyse",
                    "rapprochement",
                ],
            }
        )
        model, brief = build_models(self.profile, job)
        result = {
            "slots": {
                "how_heard": {
                    "text": "Le poste d’Analyste des opérations chez Fallow Transit m’intéresse parce que votre équipe cherche à comprendre les retards lors de l’intégration des voyageurs et à mieux partager ses données de suivi.",
                    "evidence_ids": [],
                },
                "fit": {
                    "text": "Chez Northline Civic Services, j’ai commencé par suivre le parcours d’une demande et par repérer les étapes qui la ralentissaient. J’ai ensuite mis en place un tableau de bord pour examiner les dossiers qui s’écartaient du processus prévu. Ce travail a permis de distinguer les exceptions qui demandaient une intervention des cas qui suivaient simplement un autre chemin. J’ai aussi regroupé les rapports avec SQL pour que les équipes disposent des mêmes données de service chaque semaine. Lorsque des enregistrements ne concordaient pas, j’ai étudié les écarts puis documenté les règles de rapprochement avec les personnes qui les appliquaient. Chez Fallow Transit, je commencerais par examiner un parcours concret avec les équipes. Nous pourrions ensuite convenir des étapes à suivre, des données à recueillir et des règles qui rendraient les mesures comparables dans les rapports.",
                    "evidence_ids": ["EV-ACH-001", "EV-ACH-002", "EV-ACH-003"],
                },
                "thanks": {
                    "text": "Je vous remercie pour votre attention. Je suis disponible pour un entretien afin de discuter des difficultés que vous observez dans le parcours des voyageurs et du suivi que votre équipe souhaite mettre en place.",
                    "evidence_ids": [],
                },
            }
        }
        letter = build_letter(model, job, self.profile, brief, result)
        with tempfile.TemporaryDirectory(prefix="rolecraft-french-") as temporary:
            documents = publish(Path(temporary), "french", {"cv": model["cv"], "letter": letter})
            self.assertTrue((documents / "letter.pdf").is_file())
            self.assertIn("curriculum vitæ", letter["blocks"][-1]["text"])

    @unittest.skipUnless(os.environ.get("JA_TEST_RENDER"), "Set JA_TEST_RENDER for PDF/DOCX tests")
    def test_swiss_italian_and_french_english_document_pairs(self):
        base_slots = read_object(FIXTURE / "letter-uk.json")["slots"]
        maps = {
            "swiss": {"intro": "opening", "qualifications": "evidence", "value": "motivation"},
            "italy": {
                "position_motivation": "opening",
                "experience_fit": "evidence",
                "contribution_close": "motivation",
            },
            "france": {"vous": "opening", "moi": "evidence", "nous": "motivation"},
        }
        for key, country, city, variant in (
            ("ch-de", "CH", "Zürich", "swiss"),
            ("ch-fr", "CH", "Geneva", "swiss"),
            ("ch-it", "CH", "Lugano", "swiss"),
            ("it", "IT", "Rome", "italy"),
            ("fr", "FR", "Paris", "france"),
        ):
            with (
                self.subTest(key=key),
                tempfile.TemporaryDirectory(prefix="rolecraft-new-market-") as tmp,
            ):
                job = read_job({**self.base, "country": country, "city": city, "region": ""})
                model, brief = build_models(self.profile, job)
                slots = {slot: base_slots[original] for slot, original in maps[variant].items()}
                if variant == "italy":
                    slots["contribution_close"] = {
                        "text": "I would begin by following one passenger journey with your delivery teams. Together we could identify where delays occur and agree on which records show them reliably. I would welcome the opportunity to discuss that approach and hear which part of the service Fallow Transit wants to improve first.",
                        "evidence_ids": [],
                    }
                if variant == "france":
                    slots["close"] = {
                        "text": "I would welcome the chance to discuss the role and how I would approach the service measures your delivery teams need. Thank you for considering my application.",
                        "evidence_ids": [],
                    }
                letter = build_letter(model, job, self.profile, brief, {"slots": slots})
                target = publish(Path(tmp), key, {"cv": model["cv"], "letter": letter})
                self.assertEqual(
                    {
                        "cv.pdf",
                        "cv.docx",
                        "letter.pdf",
                        "letter.docx",
                        "doc-model.json",
                        "doc-source.sha256",
                    },
                    {item.name for item in target.iterdir()},
                )
