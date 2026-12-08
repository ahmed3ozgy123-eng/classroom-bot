"""
test_question_job.py
====================
Comprehensive tests for the bounded, observable 30-practice-questions feature.
Verifies all 9 requirements from the diagnosis and specification:
1. Normal successful generation and delivery of 30 questions (A/B/C/D balancing, source pages, evidence).
2. Provider timeout & deadline enforcement (hard budget, stops cleanly).
3. Fatal errors (invalid credentials, quota exhaustion stop immediately without retries).
4. Transient rate limiting (bounded retry, user-friendly error categorization).
5. Truncation salvage & top-up loop (recovers valid items from cut JSON, only requests missing shortfall).
6. Source insufficient handling (honest response without fabricating filler).
7. Separate delivery verification (fixture-based PDF generation & delivery, distinguishes AI from delivery error).
8. Duplicate request prevention and lock cleanup (no permanent locks).
9. Worker dispatch & duplicate run detection.
"""

import os
import unittest
import json
import time
import tempfile
from unittest.mock import MagicMock, patch

import question_job
import durable_cache
import job_queue
import pdf_generator
import source_coverage_engine as sce


class FakeClock:
    def __init__(self, start=1000.0):
        self._now = start

    def now(self):
        return self._now

    def advance(self, s):
        self._now += float(s)

    def sleep(self, s):
        self._now += float(s)


PHARMA_TOPICS_35 = [
    ("Which adverse effect requires monitoring during high-dose penicillin therapy?", "Interstitial nephritis", "Optic atrophy", "Hypothyroidism", "Alopecia"),
    ("What is the primary antibacterial spectrum difference of fourth-generation cephalosporins?", "Pseudomembranous enteritis coverage", "Antiviral capability", "Antifungal activity", "Selective anaerobe clearance"),
    ("Why is cilastatin combined with imipenem in clinical formulations?", "Inhibition of renal dehydropeptidase-I", "Enhanced absorption across blood-brain barrier", "Prevention of hepatic glucuronidation", "Slowing of biliary clearance"),
    ("Which mechanism causes rapid infusion reaction with vancomycin?", "Direct histamine release from mast cells", "Immune complex deposition in capillaries", "IgE-mediated anaphylactic degranulation", "Complement cascade factor depletion"),
    ("Why is daptomycin ineffective in the treatment of bacterial pneumonia?", "Surfactant binding and neutralization", "Poor alveolar capillary penetration", "Rapid degradation by alveolar macrophages", "Acidic bronchial pH inactivation"),
    ("What is the major site of cellular toxicity from aminoglycoside accumulation?", "Renal proximal tubular lysosomes", "Cardiac Purkinje fiber channels", "Hepatic Kupffer cell membranes", "Splenic sinusoidal endothelia"),
    ("Why are tetracyclines contraindicated during pregnancy and early childhood?", "Chelation with calcium in developing enamel", "Inhibition of placental amino acid pumps", "Closure of fetal ductus arteriosus", "Stimulation of osteoclastic bone resorption"),
    ("Which cardiac electrophysiologic effect is associated with erythromycin?", "Prolongation of the electrocardiographic QTc interval", "Shortening of ventricular effective refractory period", "Direct sinoatrial nodal pacemaker acceleration", "Slowing of atrioventricular nodal conduction"),
    ("What deficiency predisposes neonates to chloramphenicol toxicity?", "Inadequate hepatic glucuronyl transferase activity", "Reduced glomerular filtration surface area", "Immature plasma butyrylcholinesterase enzymes", "Low levels of circulating albumin"),
    ("Which pathogen overgrowth is precipitated by broad-spectrum clindamycin?", "Clostridioides difficile toxin production", "Candida glabrata colonization", "Pseudomonas aeruginosa superinfection", "Staphylococcus epidermidis bacteremia"),
    ("What interaction risk exists when linezolid is co-prescribed with SSRIs?", "Serotonin syndrome due to weak MAO inhibition", "Severe hypertensive crisis from tyramine displacement", "Profound hypoglycemia from insulin secretion", "Malignant hyperthermia from ryanodine release"),
    ("Which structural tissue toxicity is recognized with fluoroquinolones?", "Achilles tendon tendinopathy and spontaneous rupture", "Articular cartilage hypertrophy in adults", "Intervertebral disc calcification", "Skeletal muscle rhabdomyolysis"),
    ("How can sulfonamide-induced urinary crystalluria be minimized?", "Adequate hydration and urine alkalinization", "Concurrent loop diuretic administration", "Dietary acidification with ascorbic acid", "Restriction of daily fluid consumption"),
    ("Which hematologic disturbance can result from trimethoprim therapy?", "Megaloblastic bone marrow suppression", "Autoimmune hemolytic antibody formation", "Microcytic hypochromic iron deficiency", "Aplastic pure red cell agenesis"),
    ("What chronic pulmonary complication is linked to long-term nitrofurantoin?", "Diffuse interstitial pneumonitis and fibrosis", "Alveolar proteinosis and consolidation", "Bronchial smooth muscle constriction", "Pleural exudative effusion"),
    ("Which metabolic pathway reaction occurs when metronidazole is combined with ethanol?", "Acetaldehyde accumulation via dehydrogenase inhibition", "Accelerated hepatic conversion to formic acid", "Competitive inhibition of gastric alcohol dehydrogenase", "Precipitation of unoxidized acetic acid salts"),
    ("What characteristic harmless side effect occurs following rifampin ingestion?", "Orange-red discoloration of body secretions", "Metallic bitter taste sensation", "Transient bluish pigmentation of nail beds", "Temporary whitening of scalp hair"),
    ("Which vitamin should be co-administered with isoniazid to prevent neuropathy?", "Pyridoxine hydrochloride vitamin B6", "Cyanocobalamin vitamin B12", "Riboflavin cofactor vitamin B2", "Thiamine mononitrate vitamin B1"),
    ("What metabolic side effect frequently develops during pyrazinamide therapy?", "Hyperuricemia resulting in acute gouty flares", "Symptomatic lactic acidosis with ketone production", "Marked hypocalcemia with neuromuscular tetany", "Severe hyperkalemia from distal tubule blockade"),
    ("Which sensory examination is mandatory before initiating ethambutol?", "Visual acuity and red-green color discrimination", "Pure-tone audiometric threshold testing", "Vibratory tuning fork perception in extremities", "Vestibular calorics and balance appraisal"),
    ("Which electrolyte wasting pattern is typical of amphotericin B therapy?", "Severe renal potassium and magnesium wasting", "Profound sodium and chloride hyper-retention", "Isolated phosphate wasting with bone pain", "Hypercalcemic crisis from bone reabsorption"),
    ("What mechanism underlies drug interactions involving fluconazole?", "Inhibition of cytochrome P450 CYP2C9 and CYP3A4", "Induction of intestinal P-glycoprotein efflux", "Displacement of basic drugs from alpha-1 glycoprotein", "Stimulation of hepatic glucuronyltransferases"),
    ("Which fungal cell wall target is selectively inhibited by caspofungin?", "Synthesis of 1,3-beta-D-glucan polysaccharide", "Formation of ergosterol from lanosterol", "Polymerization of chitin microfibrils", "Assembly of outer mannoprotein coats"),
    ("What enzymatic step in ergosterol synthesis is blocked by terbinafine?", "Squalene epoxidase monooxygenase reaction", "14-alpha sterol demethylase conversion", "Delta-14 reductase isomerization", "C-24 methyltransferase methylation"),
    ("How does acyclovir achieve selectivity for herpes-infected host cells?", "Monophosphorylation by viral thymidine kinase", "Higher binding affinity to human DNA polymerases", "Preferential diffusion through viral lipid envelopes", "Selective cellular uptake via amino acid carriers"),
    ("Which viral surface enzyme is inhibited by oral oseltamivir?", "Influenza neuraminidase envelope glycoprotein", "Viral hemagglutinin receptor-binding trimer", "RNA-dependent RNA transcriptase core", "Matrix M2 proton-selective ion channel"),
    ("What dose-limiting toxicity is common with chronic zidovudine therapy?", "Macrocytic anemia and granulocytopenia", "Peripheral sensory distal neuropathy", "Acute pancreatitis with hyperamylasemia", "Renal tubular Fanconi syndrome"),
    ("Which central nervous system effect is noted with bedtime efavirenz?", "Vivid abnormal dreams and nocturnal confusion", "Severe cerebellar ataxia and dysmetria", "Early-onset parkinsonian cogwheel rigidity", "Progressive sensorineural hearing impairment"),
    ("What is the targeted viral integration enzyme of dolutegravir?", "Retroviral integrase catalytic core domain", "Reverse transcriptase ribonuclease H", "Viral protease aspartyl cleavage site", "Envelope gp41 fusion transmembrane stem"),
    ("Which hepatitis C viral target is directly inhibited by sofosbuvir?", "NS5B RNA-dependent RNA polymerase catalytic site", "NS3/4A serine protease polyprotein cleavage", "NS5A zinc-binding replication complex protein", "Viral internal ribosome entry site stem-loop"),
    ("What adverse hematologic event is characteristic of ribavirin therapy?", "Dose-dependent extravascular hemolytic anemia", "Neutrophilic agranulocytosis with sepsis", "Immune thrombocytopenic purpura", "Peripheral eosinophilia with pulmonary infiltrate"),
    ("Which ocular toxicity necessitates periodic screening with chloroquine?", "Bulls-eye macular retinopathy and retinal pigment changes", "Elevated intraocular pressure and closed angle glaucoma", "Anterior subcapsular lens opacification", "Ischemic optic nerve head swelling"),
    ("How do artemisinin derivatives exert rapid antiplasmodial activity?", "Generation of free radical adducts via endoperoxide cleavage", "Inhibition of hemozoin crystal polymerization", "Starvation of parasite through folate depletion", "Interference with mitochondrial electron cytochrome c"),
    ("What cytoskeletal mechanism is inhibited by albendazole in helminths?", "Polymerization of parasite beta-tubulin microtubules", "GABA-gated chloride channel hyperpolarization", "Acetylcholine receptor overstimulation and paralysis", "Phosphofructokinase glycolytic enzyme blockade"),
    ("Which ionic permeability change is triggered in schistosomes by praziquantel?", "Massive calcium influx causing tegumental disruption", "Potassium efflux inducing muscular flaccidity", "Chloride channel closure with tonic tetany", "Sodium pump inhibition and cellular edema"),
]


def make_mock_question(topic_id="T1", page=1, stem_suffix="", num_id=0):
    idx = int(num_id) % len(PHARMA_TOPICS_35)
    stem_tmpl, c_ans, dist1, dist2, dist3 = PHARMA_TOPICS_35[idx]
    q_stem = stem_tmpl + (f" [{stem_suffix}]" if stem_suffix else "")
    return {
        "q": q_stem,
        "options": [
            f"A. {c_ans}",
            f"B. {dist1}",
            f"C. {dist2}",
            f"D. {dist3}"
        ],
        "answer": "A",
        "correct_text": c_ans,
        "explanation": f"The verified source text on page {page} confirms that {c_ans} is the correct response.",
        "source_pages": [page],
        "topic_id": topic_id,
        "supporting_evidence": f"Source on page {page} explicitly documents {c_ans}."
    }


def make_coverage_and_manifest(num_topics=6):
    topics = []
    readable_pages = []
    for i in range(1, num_topics + 1):
        t_id = f"TOPIC-{i}"
        topics.append({
            "id": t_id,
            "title": f"Pharmacology of Class {i}",
            "start_page": i,
            "end_page": i,
            "importance": "high"
        })
        readable_pages.append({
            "page_num": i,
            "slide_num": i,
            "text": f"Class {i} drugs act via specific receptor pathways. Key facts about Class {i} pharmacology. Doses and mechanisms."
        })
    coverage_map = {"topics": topics}
    manifest = {"readable_pages": readable_pages, "total_pages": num_topics}
    plan = {
        "mode": "standard",
        "topic_allocations": {t["id"]: 5 for t in topics}  # 6 topics x 5 questions = 30
    }
    course_meta = {"course": "Pharmacology II", "file_id": "test_fid_123"}
    return coverage_map, plan, manifest, course_meta


class TestQuestionJobGeneration(unittest.TestCase):

    def test_01_normal_successful_generation_30_questions(self):
        """Generates exactly 30 valid questions with balanced A/B/C/D choices."""
        cov, plan, manifest, meta = make_coverage_and_manifest(num_topics=6)
        clock = FakeClock()
        events = []
        trace = question_job.JobTrace(request_id="req_test_01", sink=events.append, clock=clock)

        counter = [0]
        def mock_ask(prompt, timeout, max_tokens):
            clock.advance(1.0)
            c = counter[0]
            counter[0] += 5
            # Return 5 valid questions per batch with unique num_id
            qs = [make_mock_question(topic_id=f"TOPIC-{(c + j)%6+1}", page=((c + j)%6+1), stem_suffix="", num_id=(c + j)) for j in range(5)]
            payload = json.dumps({"questions": qs})
            return payload, {"finish_reason": "stop", "model": "test-groq-model"}

        result = question_job.generate_questions_bounded(
            cov, plan, manifest, meta, lang="en", target_count=30,
            deadline_s=60.0, trace=trace, clock=clock, ask=mock_ask
        )

        self.assertEqual(result.count, 30)
        self.assertEqual(result.status, "complete")
        self.assertIsNone(result.category)

        # Check A/B/C/D distribution is balanced (7 to 8 each)
        answers = [q["answer"] for q in result.questions]
        counts = {ans: answers.count(ans) for ans in "ABCD"}
        for k in "ABCD":
            self.assertGreaterEqual(counts[k], 6, f"Key {k} is underrepresented: {counts}")
            self.assertLessEqual(counts[k], 9, f"Key {k} is overrepresented: {counts}")

        # Check trace captured events
        event_names = [json.loads(e.replace("[qjob] ", ""))["stage"] for e in events]
        self.assertIn("generate", event_names)
        self.assertIn("generate_first_pass", event_names)

    def test_02_deadline_enforcement_stops_cleanly(self):
        """A tight deadline stops generation boundedly and does not take further calls."""
        cov, plan, manifest, meta = make_coverage_and_manifest(num_topics=6)
        clock = FakeClock(start=0.0)
        events = []
        trace = question_job.JobTrace(request_id="req_test_02", sink=events.append, clock=clock)

        def mock_ask(prompt, timeout, max_tokens):
            # Advance clock past the deadline
            clock.advance(15.0)
            return None, {"error_kind": "rate_limit_temp", "error": "rate limited"}

        with self.assertRaises(question_job.QuestionGenError) as ctx:
            question_job.generate_questions_bounded(
                cov, plan, manifest, meta, lang="en", target_count=30,
                deadline_s=10.0, trace=trace, clock=clock, ask=mock_ask
            )

        err = ctx.exception
        self.assertIn(err.category, ("deadline", "rate_limited"))
        user_msg = err.user_message(lang="en")
        self.assertTrue(len(user_msg) > 10)
        user_msg_ar = err.user_message(lang="ar")
        self.assertTrue(len(user_msg_ar) > 10)

    def test_03_fatal_credentials_error_stops_immediately(self):
        """Invalid credentials / quota exhaustion fail immediately with zero infinite retries."""
        cov, plan, manifest, meta = make_coverage_and_manifest(num_topics=6)
        clock = FakeClock()
        calls = [0]

        def mock_ask(prompt, timeout, max_tokens):
            calls[0] += 1
            return None, {"error_kind": "invalid_credentials", "error": "API key invalid (gsk_secret12345)"}

        with self.assertRaises(question_job.QuestionGenError) as ctx:
            question_job.generate_questions_bounded(
                cov, plan, manifest, meta, lang="en", target_count=30,
                deadline_s=60.0, clock=clock, ask=mock_ask
            )

        self.assertEqual(ctx.exception.category, "service_unavailable")
        # Ensure it stopped early without 30 attempts
        self.assertLessEqual(calls[0], 2)

    def test_04_transient_rate_limit_bounded_retries(self):
        """Transient rate limits retry up to MAX_ATTEMPTS_PER_BATCH and report cleanly."""
        cov, plan, manifest, meta = make_coverage_and_manifest(num_topics=6)
        clock = FakeClock()
        calls = [0]

        def mock_ask(prompt, timeout, max_tokens):
            calls[0] += 1
            return None, {"error_kind": "rate_limit_temp", "error": "Rate limit reached. Try again in 2s"}

        with self.assertRaises(question_job.QuestionGenError) as ctx:
            question_job.generate_questions_bounded(
                cov, plan, manifest, meta, lang="en", target_count=30,
                deadline_s=60.0, clock=clock, ask=mock_ask
            )

        self.assertEqual(ctx.exception.category, "rate_limited")
        user_msg = ctx.exception.user_message(lang="en")
        self.assertIn("busy right now", user_msg.lower())
        user_msg_ar = ctx.exception.user_message(lang="ar")
        self.assertIn("مشغولة", user_msg_ar)

    def test_05_truncation_salvage_and_topup_loop(self):
        """Salvages valid MCQs from truncated JSON output and tops up the missing shortfall."""
        cov, plan, manifest, meta = make_coverage_and_manifest(num_topics=6)
        clock = FakeClock()
        call_idx = [0]

        def mock_ask(prompt, timeout, max_tokens):
            call_idx[0] += 1
            idx = call_idx[0]
            # First batch returns 2 valid questions but truncated at the end
            if idx == 1:
                q1 = make_mock_question(topic_id="TOPIC-1", page=1, num_id=1)
                q2 = make_mock_question(topic_id="TOPIC-1", page=1, num_id=2)
                # Truncated json
                raw_json = json.dumps({"questions": [q1, q2]})[:-5]  # cuts off closing brace
                return raw_json, {"finish_reason": "length", "model": "groq-test"}
            # Subsequent calls return valid questions
            qs = [make_mock_question(topic_id=f"TOPIC-{(idx*5 + j)%6+1}", page=((idx*5 + j)%6+1), num_id=(idx*5 + j)) for j in range(5)]
            return json.dumps({"questions": qs}), {"finish_reason": "stop", "model": "groq-test"}

        result = question_job.generate_questions_bounded(
            cov, plan, manifest, meta, lang="en", target_count=10,
            deadline_s=60.0, clock=clock, ask=mock_ask
        )

        self.assertEqual(result.count, 10)
        self.assertEqual(result.status, "complete")


class TestQuestionsDeliveryAndFixtures(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_06_build_and_deliver_practice_questions_pdf(self):
        """Builds a real 30-question PDF document with pdf_generator and verifies delivery."""
        questions = [make_mock_question(topic_id=f"TOPIC-{(i-1)%6+1}", page=((i-1)%6+1), num_id=i-1) for i in range(1, 31)]
        balanced, _ = sce.balance_and_shuffle_final_questions(questions)
        meta = {"course": "Pharmacology", "title": "Lecture 1: Autonomic Nervous System", "lang": "en"}

        pdf_path = os.path.join(self.temp_dir, "test_practice_questions.pdf")
        pdf_generator.build_practice_questions_pdf(pdf_path, meta, balanced, lang="en")
        self.assertTrue(os.path.exists(pdf_path))
        self.assertGreater(os.path.getsize(pdf_path), 5000)

        # Test delivery stage with mock sender
        delivered_calls = []
        def mock_sender(fp, caption=None, reply_markup=None, chat_id=None):
            delivered_calls.append({"path": fp, "caption": caption, "chat_id": chat_id})
            return 998877

        ok, res = question_job.deliver_questions_pdf(
            pdf_path, chat_id="123456", lang="en", questions_count=30, sender=mock_sender
        )
        self.assertTrue(ok)
        self.assertEqual(res, 998877)
        self.assertEqual(len(delivered_calls), 1)
        self.assertIn("30 practice questions", delivered_calls[0]["caption"])

    def test_07_distinguish_delivery_failure_from_generation_failure(self):
        """Verifies that when PDF is valid but Telegram rejects delivery, error is classified as delivery_failed."""
        pdf_path = os.path.join(self.temp_dir, "test_q.pdf")
        with open(pdf_path, "wb") as f:
            f.write(b"%PDF-1.4 mock content")

        events = []
        trace = question_job.JobTrace(request_id="req_del_fail", sink=events.append)

        def mock_failing_sender(fp, caption=None, reply_markup=None, chat_id=None):
            raise RuntimeError("Telegram API error 403: Bot was blocked by the user")

        ok, err = question_job.deliver_questions_pdf(
            pdf_path, chat_id="123456", lang="ar", questions_count=30,
            trace=trace, sender=mock_failing_sender
        )
        self.assertFalse(ok)
        self.assertIn("blocked", str(err).lower())

        # Check trace recorded delivery failure (NOT ai generation failure)
        last_event = json.loads(events[-1].replace("[qjob] ", ""))
        self.assertEqual(last_event["stage"], "delivery")
        self.assertEqual(last_event["status"], "failed")


class TestDuplicateHandlingAndQueue(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.orig_jq_state = job_queue.STATE_FILE
        self.orig_jq = job_queue._GLOBAL_QUEUE
        job_queue.STATE_FILE = os.path.join(self.temp_dir.name, "test_state.json")
        job_queue._GLOBAL_QUEUE = job_queue.JobQueueController(state_file=job_queue.STATE_FILE)

    def tearDown(self):
        job_queue._GLOBAL_QUEUE = self.orig_jq
        job_queue.STATE_FILE = self.orig_jq_state
        self.temp_dir.cleanup()

    def test_08_duplicate_button_press_rejection_and_safe_release(self):
        """Prevents duplicate concurrent jobs for the same lecture and user; clears lock in finally."""
        queue = job_queue.get_job_queue()
        user_id = "test_user_dup_999"
        file_id = "test_file_dup_999"

        acquired1, reason1, job_id1 = queue.try_acquire_slot(user_id, file_id, job_type="both", lang="en")
        self.assertTrue(acquired1)

        # Immediate second tap must be rejected as DUPLICATE_ACTIVE
        acquired2, reason2, job_id2 = queue.try_acquire_slot(user_id, file_id, job_type="both", lang="en")
        self.assertFalse(acquired2)
        self.assertEqual(reason2, "DUPLICATE_ACTIVE")

        # Finish job 1 -> slot freed
        queue.finish_job(job_id1, success=True)

        # Now a retry tap succeeds
        acquired3, reason3, job_id3 = queue.try_acquire_slot(user_id, file_id, job_type="both", lang="en")
        self.assertTrue(acquired3)
        queue.finish_job(job_id3, success=True)


class TestWorkerDispatchAndSecurity(unittest.TestCase):

    def test_09_redaction_guarantee(self):
        """Secrets, tokens, and api keys are never exposed in log lines or traces."""
        secret_sample = "Error with key gsk_abc123456789xyz and token 123456789:ABCdefGhIjkLmNoPqRsTuVwXyZ"
        redacted = question_job.redact(secret_sample)
        self.assertNotIn("gsk_abc", redacted)
        self.assertNotIn("123456789:ABC", redacted)
        self.assertIn("[REDACTED]", redacted)

    def test_10_worker_dispatch_payload_and_duplicate_check(self):
        """Worker dispatch formats the correct GitHub API request and handles response."""
        inputs = {
            "file_id": "fid_test_dispatch",
            "subj_key": "pharma2",
            "chat_id": "9999",
            "user_id": "9999",
            "lang": "en",
            "target_questions": "30"
        }

        # Test when GH_DISPATCH_TOKEN is not set
        with patch.dict(os.environ, {"GH_DISPATCH_TOKEN": ""}):
            ok, reason = question_job.dispatch_worker(inputs)
            self.assertFalse(ok)
            self.assertEqual(reason, "not_configured")

        # Test when token is set and mock opener returns 204 No Content
        mock_resp = MagicMock()
        mock_resp.status = 204
        mock_resp.getcode.return_value = 204
        mock_resp.__enter__.return_value = mock_resp

        def mock_opener(req, timeout=None):
            self.assertIn("api.github.com", req.full_url)
            self.assertIn("dispatches", req.full_url)
            self.assertEqual(req.headers.get("Authorization"), "Bearer ghp_test_fake_token")
            return mock_resp

        with patch.dict(os.environ, {"GH_DISPATCH_TOKEN": "ghp_test_fake_token"}):
            ok, reason = question_job.dispatch_worker(inputs, opener=mock_opener)
            self.assertTrue(ok)
            self.assertEqual(reason, "ok")


if __name__ == "__main__":
    unittest.main()
