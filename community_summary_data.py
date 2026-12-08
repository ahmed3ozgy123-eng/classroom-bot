"""
Community Pharmacy Practice (PPC 501) Study Guide Modules
Cairo University Faculty of Pharmacy • Fall 2026 / 2027
Based on the Theoretical Book (Symptoms in the Pharmacy)
"""

COMMUNITY_INTRO_MODULE = {
    "what_is_this_about": (
        "This introductory lecture establishes the professional scope, regulatory framework, and clinical consultation "
        "protocols of Community Pharmacy Practice. As the most accessible primary healthcare destination, the community pharmacy "
        "delivers both prescription dispensing and the triage and treatment of minor self-limiting ailments. The module details the legal "
        "classification of medicines (POM, P, GSL), the operational workflow of the Minor Ailments Scheme, standardized clinical questioning "
        "mnemonics (WWHAM and ASMETHOD), effective communication strategies (open versus closed questions, ICE framework), and critical 'Red Flag' "
        "referral criteria requiring immediate physician intervention."
    ),
    "definitions": [
        ("Minor Ailment", "An acute, uncomplicated, self-limiting health condition that can be safely assessed, diagnosed, and managed by a community pharmacist without requiring medical prescription."),
        ("Prescription-Only Medicine (POM)", "Medicines requiring a valid legal prescription from an authorized registered medical practitioner, dentist, or independent prescriber prior to dispensing."),
        ("Pharmacy Medicine (P)", "Medicines that can be sold without a medical prescription, but only under the personal supervision and clinical guidance of a registered community pharmacist."),
        ("General Sales List (GSL)", "Over-the-counter medicines possessing an exceptionally high safety profile that may be purchased from any retail outlet with reasonable security (e.g., supermarkets)."),
        ("WWHAM Protocol", "Standardized consultation mnemonic: Who is it for?, What are the symptoms?, How long have symptoms been present?, Action already taken?, Medication already being taken?"),
        ("ASMETHOD Framework", "Comprehensive clinical screening mnemonic: Age/Appearance, Symptoms, Medication history, Other medical conditions, Time/duration, History of previous episodes, Onset, Danger symptoms (Red Flags)."),
        ("Red Flag Symptoms", "Clinical alarm signs (e.g., unexplained weight loss, hemoptysis, hematemesis, severe intractable pain) signaling potential malignant or life-threatening systemic disease that mandate urgent medical referral.")
    ],
    "sections": [
        {
            "heading": "1. Scope of Practice & The Minor Ailments Scheme",
            "slide_ref": "Pages 1-3",
            "body": (
                "Community pharmacies occupy a strategic position in primary care, providing an open, appointment-free access point for patient triage. "
                "Under the Minor Ailments Scheme, pharmacists evaluate presenting symptoms, differentiate benign conditions from serious pathology, "
                "and recommend evidence-based Over-The-Counter (OTC) therapies or lifestyle counseling. This service alleviates congestion in emergency "
                "departments and primary healthcare centers while ensuring prompt patient relief. Crucially, the pharmacist operates as a clinical gatekeeper, "
                "identifying inappropriate self-medication, detecting adverse drug interactions, and ensuring medication adherence."
            ),
            "analogy": "The community pharmacist acts like an air traffic controller on the runway of healthcare: clearing safe, uncomplicated minor flights (self-limiting ailments) for quick landing while immediately redirecting troubled aircraft (red flags) to emergency runways."
        },
        {
            "heading": "2. Legal Classification of Medicinal Products",
            "slide_ref": "Pages 4-6",
            "body": (
                "Pharmaceutical legislation establishes three primary distribution classes: (1) Prescription-Only Medicines (POM): Restricted due to potential toxicity, "
                "narrow therapeutic index, or dependency risks (e.g., systemic antibiotics, antihypertensives, strong analgesics). (2) Pharmacy Medicines (P): Available "
                "exclusively in registered pharmacies under direct pharmacist supervision, permitting professional screening of contraindications and drug interactions "
                "(e.g., sumatriptan for migraine, omeprazole 20 mg for heartburn). (3) General Sales List (GSL): Retained for minor self-limiting conditions with minimal toxicity "
                "in standard quantities (e.g., small pack sizes of paracetamol, throat lozenges)."
            ),
            "analogy": None
        },
        {
            "heading": "3. Clinical Consultation Protocols: WWHAM & ASMETHOD",
            "slide_ref": "Pages 7-9",
            "body": (
                "To prevent clinical omission during fast-paced consultations, community pharmacists utilize validated questioning frameworks. "
                "The WWHAM mnemonic establishes essential baseline data: Who is the patient?, What are the symptoms?, How long have they lasted?, "
                "Action taken so far?, and Medications currently used. The ASMETHOD protocol provides deeper diagnostic granularity by evaluating "
                "Age/Appearance (identifying vulnerable infants or frail elderly), Symptoms, Medication, Other diseases (diabetes, renal failure), "
                "Timeframe, Onset (gradual versus sudden), and Danger symptoms. Structured questioning prevents dispensing inappropriate medicines "
                "to third-party purchasers and uncovers masked chronic pathology."
            ),
            "analogy": "Using WWHAM is like a pre-flight safety checklist for a pilot: skipping a single item (like asking about current medicines) might seem fast, but it risks a catastrophic mid-air collision between interacting drugs."
        },
        {
            "heading": "4. Patient-Centered Communication & The ICE Model",
            "slide_ref": "Pages 10-12",
            "body": (
                "Effective consultation combines structured medical questioning with open communication. Pharmacists should initiate interviews with open-ended "
                "questions ('Can you describe what you are feeling?') before funneling down to specific closed questions. The ICE framework explores the patient's "
                "Ideas ('What do you think is causing this?'), Concerns ('What are you most worried about?'), and Expectations ('What were you hoping we could do today?'). "
                "Acknowledging patient perspectives fosters clinical concordance, improves compliance with dosing schedules, and prevents dissatisfaction when "
                "an antibiotic is appropriately withheld."
            ),
            "analogy": None
        }
    ],
    "table": {
        "headers": ["Classification", "Acronym", "Dispensing Outlet", "Pharmacist Supervision", "Representative Examples"],
        "rows": [
            ["Prescription-Only Medicine", "POM", "Registered Pharmacy only", "Mandatory legal prescription required", "Amoxicillin, Atorvastatin, Tramadol"],
            ["Pharmacy Medicine", "P", "Registered Pharmacy only", "Sold under pharmacist supervision (no Rx needed)", "Sumatriptan 50mg, Omeprazole 20mg, Chlorpheniramine"],
            ["General Sales List", "GSL", "Any retail store / supermarket", "No supervision required (safe small packs)", "Paracetamol 16-tab pack, Strepsils lozenges"]
        ]
    },
    "checklist": [
        "Primary Mission: Triage and manage minor ailments while gatekeeping prescription safety and drug interactions.",
        "Medicine Tiers: POM (prescription only), P (pharmacy supervision without Rx), GSL (general sales anywhere).",
        "Consultation Mnemonics: WWHAM (quick baseline screening) and ASMETHOD (in-depth clinical diagnosis).",
        "ICE Model: Elicit Ideas, address Concerns, and manage Expectations to build therapeutic concordance.",
        "Universal Red Flags: Unexplained weight loss, hemoptysis, severe intractable pain, fever in neonates < 3 months."
    ],
    "questions": [
        {
            "q": "What is the primary operational distinction between a Pharmacy Medicine (P) and a General Sales List (GSL) medicine?",
            "options": [
                "A. GSL medicines require an electronic prescription from a hospital physician",
                "B. P medicines must be dispensed within a registered pharmacy under pharmacist supervision, while GSL medicines can be sold in any retail outlet",
                "C. P medicines are strictly administered by intravenous injection only",
                "D. GSL medicines can only be purchased by licensed nurses"
            ],
            "answer": "B — P medicines must be sold under pharmacist supervision in a pharmacy, while GSL can be sold anywhere.",
            "explanation": "Pharmacy medicines (P) do not require a prescription but must be supplied from a registered pharmacy under the personal supervision of a pharmacist to screen for contraindications, whereas GSL items can be sold in general retail stores."
        },
        {
            "q": "In the ASMETHOD consultation framework, what does the letter 'D' specifically evaluate?",
            "options": [
                "A. Dental hygiene score",
                "B. Dosage form preference of the patient",
                "C. Danger symptoms (Red flags) requiring immediate medical referral",
                "D. Discount eligibility for low-income patients"
            ],
            "answer": "C — Danger symptoms (Red flags) requiring immediate medical referral.",
            "explanation": "In ASMETHOD (Age, Symptoms, Medication, Other illness, Time, History, Onset, Danger symptoms), 'D' represents danger symptoms or red flags that mandate immediate referral to a physician."
        }
    ]
}


COMMUNITY_RESPIRATORY_MODULE = {
    "what_is_this_about": (
        "This comprehensive respiratory chapter addresses the community pharmacy assessment and OTC management of common upper respiratory "
        "complaints, centering on Acute Cough, Common Cold, Allergic Rhinitis, and Sore Throat. The module details the clinical differentiation "
        "between productive (chesty) and non-productive (dry/tickly) coughs, the mechanism and safe use of expectorants (Guaifenesin) versus "
        "antitussives (Dextromethorphan), oral versus topical decongestants, the critical hazard of Rhinitis Medicamentosa, Centor criteria for sore throat "
        "triage, and life-threatening red flags (hemoptysis, peritonsillar quinsy, acute epiglottitis)."
    ),
    "definitions": [
        ("Productive (Chesty) Cough", "A cough associated with excessive bronchial mucus/phlegm production aimed at clearing the tracheobronchial tree; should NEVER be suppressed with antitussives."),
        ("Non-Productive (Dry) Cough", "A tickly, irritant cough without sputum production, frequently triggered by viral mucosal inflammation or post-nasal drip; treated with cough suppressants (antitussives)."),
        ("Guaifenesin", "An expectorant that increases respiratory tract fluid volume and reduces mucus viscosity, facilitating mucociliary expulsion of secretions."),
        ("Dextromethorphan", "A non-opioid synthetic morphinan derivative acting centrally on the medullary cough center and sigma-1 receptors to raise the cough threshold without respiratory depression."),
        ("Rhinitis Medicamentosa", "Severe rebound nasal congestion and mucosal hypertrophy caused by the overuse of topical sympathomimetic nasal sprays (oxymetazoline/xylometazoline) beyond 5 to 7 days."),
        ("Centor Criteria", "Clinical scoring system predicting bacterial (Group A Streptococcus) pharyngitis: tonsillar exudate, tender anterior cervical lymphadenopathy, fever > 38°C, and ABSENCE of cough."),
        ("Quinsy (Peritonsillar Abscess)", "A severe bacterial complication of tonsillitis characterized by unilateral palatal swelling, severe trismus (inability to open mouth), hot-potato voice, and uvular deviation.")
    ],
    "sections": [
        {
            "heading": "1. Cough Classification & Pharmacotherapy",
            "slide_ref": "Pages 1-8",
            "body": (
                "Accurate cough triage begins by categorizing the symptom as productive (chesty) or non-productive (dry/tickly). "
                "In productive cough, mucociliary clearance is essential; suppressing it risks sputum retention and secondary bacterial superinfection. "
                "The drug of choice is Guaifenesin (expectorant), accompanied by generous fluid hydration. For dry, tickly coughs that disrupt sleep, "
                "central antitussives (Dextromethorphan, Pholcodine) or soothing demulcents (glycerol, simple linctus) are indicated. "
                "Codeine-containing cough syrups are restricted due to addiction, sedation, and CYP2D6 ultra-rapid metabolizer toxicity in children under 12."
            ),
            "analogy": "A productive cough is like a river carrying washed mud out of a tunnel; using a cough suppressant is like building a dam in the middle of the tunnel, causing stagnant sludge to build up and breed bacteria."
        },
        {
            "heading": "2. Decongestants & Rhinitis Medicamentosa",
            "slide_ref": "Pages 9-16",
            "body": (
                "Nasal congestion in the common cold and viral rhinitis results from vasodilation and increased capacitance of venous sinusoids in the nasal mucosa. "
                "Oral decongestants (Pseudoephedrine, Phenylephrine) stimulate alpha-1 adrenergic receptors, inducing vasoconstriction and opening airways. "
                "However, systemic sympathomimetics cause hypertension, tachycardia, and urinary retention, contraindicating their use in severe hypertension, "
                "arrhythmias, glaucoma, and MAOI therapy. Topical nasal sprays (Oxymetazoline, Xylometazoline) act rapidly within minutes without systemic burden. "
                "CRITICAL WARNING: Topical decongestants MUST be strictly limited to a maximum of 5 to 7 days; prolonged use causes receptor downregulation and severe "
                "rebound vasodilation known as Rhinitis Medicamentosa."
            ),
            "analogy": "Topical nasal sprays are like a credit card for nasal breathing: great for short-term emergency cash flow, but if you swipe it for more than 5 days, you end up in crippling congestion debt that is much harder to pay off."
        },
        {
            "heading": "3. Allergic Rhinitis & Antihistamines",
            "slide_ref": "Pages 17-22",
            "body": (
                "Allergic rhinitis presents with sneezing, watery rhinorrhea, bilateral ocular pruritus, and nasal congestion following allergen exposure (pollen, dust mites). "
                "First-generation H1-antihistamines (Chlorpheniramine, Diphenhydramine) cross the blood-brain barrier, causing profound sedation, psychomotor impairment, "
                "and anticholinergic dryness/urinary retention. Second-generation agents (Cetirizine, Loratadine, Fexofenadine) are polar and lipophobic, providing once-daily "
                "symptom control with negligible sedation. For moderate-to-severe persistent allergic rhinitis, intranasal corticosteroids (Beclometasone, Fluticasone) "
                "represent the clinical gold standard, exerting potent local anti-inflammatory action with regular daily use."
            ),
            "analogy": None
        },
        {
            "heading": "4. Sore Throat Triage & Red Flag Complications",
            "slide_ref": "Pages 23-29",
            "body": (
                "Over 85% of acute pharyngitis cases are viral (rhinoviruses, adenoviruses, Epstein-Barr virus), for which systemic antibiotics provide zero therapeutic benefit. "
                "The Centor criteria help identify suspected Group A Beta-Hemolytic Streptococcal pharyngitis (GABHS). Symptomatic relief relies on paracetamol, ibuprofen, "
                "and local anesthetic/anti-inflammatory lozenges (Flurbiprofen, Benzocaine, Lidocaine). "
                "IMMEDIATE EMERGENCY REFERRAL is mandatory if the patient presents with: (1) Quinsy (peritonsillar abscess with uvular deviation and trismus), "
                "(2) Acute Epiglottitis (stridor, difficulty breathing, drooling saliva, leaning forward), or (3) Persistent dysphagia or hoarseness > 3 weeks."
            ),
            "analogy": None
        }
    ],
    "table": {
        "headers": ["Medication Class", "Representative Agents", "Mechanism of Action", "Primary Clinical Indication", "Key Precautions / Contraindications"],
        "rows": [
            ["Expectorant", "Guaifenesin", "Increases fluid volume & thins sputum viscosity", "Productive (chesty) wet cough", "Ensure adequate oral hydration; avoid in dry cough"],
            ["Antitussive (Suppressant)", "Dextromethorphan, Pholcodine", "Centrally elevates medullary cough threshold", "Dry, tickly, non-productive cough", "Contraindicated in asthma, COPD, and productive cough"],
            ["Oral Decongestant", "Pseudoephedrine, Phenylephrine", "Systemic alpha-1 adrenergic vasoconstriction", "Severe nasal congestion in cold/sinusitis", "Contraindicated in hypertension, MAOIs, hyperthyroidism"],
            ["Topical Decongestant", "Oxymetazoline, Xylometazoline", "Local arteriolar alpha-adrenergic vasoconstriction", "Acute nasal blockage / catarrh", "MAXIMUM 5-7 days use (prevents Rhinitis Medicamentosa)"],
            ["2nd Gen Antihistamine", "Cetirizine, Loratadine, Fexofenadine", "Selective peripheral H1-receptor blockade", "Allergic rhinitis, hay fever, sneezing", "Minimal sedation; preferred first-line daytime allergy therapy"]
        ]
    },
    "checklist": [
        "Cough Principle: Never suppress a productive cough; give expectorants (Guaifenesin) + hydration.",
        "Dry Cough: Suppress with Dextromethorphan or soothing demulcents (simple linctus).",
        "Topical Decongestant Cap: Oxymetazoline/xylometazoline sprays strictly capped at 5-7 days (Rhinitis Medicamentosa).",
        "Oral Decongestant Caution: Screen pseudoephedrine for hypertension, heart disease, glaucoma, and MAOIs.",
        "Sore Throat Red Flags: Quinsy (trismus + uvular shift), epiglottitis (stridor + drooling), hemoptysis."
    ],
    "questions": [
        {
            "q": "Why is the use of topical sympathomimetic nasal sprays (e.g., Oxymetazoline) strictly restricted to a maximum of 5 to 7 days?",
            "options": [
                "A. To prevent catastrophic irreversible bone marrow suppression",
                "B. To avoid receptor downregulation and severe rebound nasal congestion (Rhinitis Medicamentosa)",
                "C. Because the active drug converts into an insoluble fungal toxin after 5 days",
                "D. To prevent sudden permanent loss of vocal cord motility"
            ],
            "answer": "B — To avoid receptor downregulation and severe rebound nasal congestion (Rhinitis Medicamentosa).",
            "explanation": "Prolonged use (> 5-7 days) of topical alpha-adrenergic vasoconstrictors downregulates vascular receptors, causing severe rebound vasodilation and worsening congestion known as rhinitis medicamentosa."
        },
        {
            "q": "Which of the following clinical signs in a patient presenting with sore throat is an absolute red flag requiring urgent hospital emergency referral?",
            "options": [
                "A. Mild bilateral pharyngeal redness without fever",
                "B. Clear watery rhinorrhea and mild sneezing",
                "C. Inability to swallow saliva with inspiratory stridor and drooling (suspected epiglottitis)",
                "D. A dry cough that began 24 hours ago"
            ],
            "answer": "C — Inability to swallow saliva with inspiratory stridor and drooling.",
            "explanation": "Drooling saliva, severe dysphagia, and stridor are pathognomonic alarm signs of acute epiglottitis or peritonsillar abscess, risking acute airway occlusion and death."
        }
    ]
}


COMMUNITY_GI_MODULE = {
    "what_is_this_about": (
        "This high-yield gastrointestinal module examines the community pharmacy management of Dyspepsia (Indigestion) & Heartburn (GORD), "
        "Acute Diarrhea, Constipation, and Hemorrhoids. The lecture explores the pharmacology of antacids (balancing magnesium and aluminum salts), "
        "alginates (raft formation), H2RAs, and short-term OTC PPIs. In acute diarrhea, the vital role of Oral Rehydration Salts (ORS) and glucose-sodium "
        "cotransport is emphasized over antimotility abuse. It details the mechanism and safe selection of laxatives (bulk-forming, osmotic, stimulant), "
        "and outlines the ALARMS red flag criteria for gastrointestinal malignancies."
    ),
    "definitions": [
        ("Dyspepsia", "A constellation of upper gastrointestinal symptoms including epigastric pain or burning, postprandial fullness, early satiety, and belching."),
        ("Gastroesophageal Reflux Disease (GORD)", "Retrograde movement of acidic gastric contents across an incompetent lower esophageal sphincter, causing retrosternal burning (heartburn) and acid regurgitation."),
        ("Alginates", "Natural polysaccharide polymers (sodium alginate) that react with gastric acid to form a buoyant, neutral gel 'raft' floating on top of gastric contents to physically block esophageal reflux."),
        ("Oral Rehydration Salts (ORS)", "A balanced formulation of electrolytes and glucose exploiting the active enterocyte SGLT-1 cotransporter to drive water and sodium absorption during acute diarrhea."),
        ("Loperamide", "A peripherally acting mu-opioid receptor agonist that slows intestinal circular and longitudinal smooth muscle motility, reducing bowel frequency."),
        ("Bulk-Forming Laxatives", "Indigestible hydrocolloids (Ispaghula husk, Methylcellulose) that absorb water into the bowel lumen, expanding fecal volume and mechanically stimulating peristalsis; require generous water intake."),
        ("ALARMS Red Flags", "Gastrointestinal malignancy warning mnemonic: Anemia, Loss of weight, Anorexia, Recent onset (> 55 years), Melena/hematemesis, Swallowing difficulty (dysphagia).")
    ],
    "sections": [
        {
            "heading": "1. Dyspepsia, GORD, & Antacid / PPI Pharmacology",
            "slide_ref": "Pages 1-10",
            "body": (
                "Dyspepsia and heartburn are among the most frequent self-treated ailments. Mild episodic symptoms respond rapidly to Antacids and Alginates. "
                "Antacid formulation requires combining Magnesium salts (which cause osmotic diarrhea) with Aluminum salts (which cause constipation) "
                "to maintain bowel neutrality. Sodium bicarbonate acts within seconds but carries systemic sodium absorption risks (dangerous in hypertension, "
                "heart failure, and renal disease) and acid rebound. Alginates create a physical gel raft protecting the esophageal mucosa. "
                "For frequent heartburn, OTC Proton Pump Inhibitors (Omeprazole, Pantoprazole 20 mg once daily before breakfast) provide superior acid suppression "
                "by irreversibly inhibiting H+/K+ ATPase, but OTC dispensing must be capped at 14 days without physician review."
            ),
            "analogy": "An antacid is like dumping fire extinguisher powder directly onto burning stomach acid; an alginate is like putting a tight fireproof lid on top of the cooking pot so boiling grease cannot splash up into the exhaust hood (esophagus)."
        },
        {
            "heading": "2. Acute Diarrhea & The Primacy of ORS",
            "slide_ref": "Pages 11-18",
            "body": (
                "Acute diarrhea is primarily viral (Rotavirus, Norovirus) and self-limiting. The paramount clinical objective is preventing life-threatening "
                "dehydration and electrolyte depletion, not artificially freezing bowel motility. Oral Rehydration Salts (ORS) exploit intact SGLT-1 "
                "sodium-glucose cotransporters in enterocytes: active absorption of glucose molecules carries sodium and water along osmotic gradients. "
                "Loperamide (mu-opioid agonist) may be used by adults for social/work convenience, but it is strictly contraindicated in children under 12, "
                "and in acute bacterial dysentery (fever and bloody/mucoid stools) where slowing motility traps invasive enterotoxins in the colon, "
                "risking toxic megacolon."
            ),
            "analogy": "During severe diarrhea, enterocytes are like a leaky bucket; ORS acts like an active bilge pump that continuously pumps water and salt back into the boat's hull using glucose as fuel."
        },
        {
            "heading": "3. Classification & Safe Selection of Laxatives",
            "slide_ref": "Pages 19-24",
            "body": (
                "Constipation is treated progressively: (1) Lifestyle modifications (dietary fiber, fluid, physical activity). "
                "(2) Bulk-forming agents (Ispaghula / Psyllium husk, Methylcellulose): First-line; take 48-72 hours to exert action and MUST be ingested with "
                "copious fluids (at least 150-250 ml water per dose) to avoid mechanical esophageal or intestinal obstruction. (3) Osmotic laxatives (Lactulose, Macrogol/PEG): "
                "Retain water in bowel lumen; Lactulose is degraded by colonic bacteria into lactic acid, safely softening stool in pregnancy and geriatrics. "
                "(4) Stimulant laxatives (Senna, Bisacodyl): Stimulate myenteric plexus to induce active propulsive waves (work in 6-12 hours); reserved for short-term use "
                "due to risks of electrolyte imbalance, abdominal cramping, and laxative dependence (cathartic colon)."
            ),
            "analogy": None
        },
        {
            "heading": "4. Hemorrhoids & ALARMS Red Flag Criteria",
            "slide_ref": "Pages 25-28",
            "body": (
                "Hemorrhoids (piles) present with bright red blood on toilet paper, perianal pruritus, and discomfort. Uncomplicated hemorrhoids are managed with "
                "dietary fiber, astringents (zinc oxide), local anesthetics (lidocaine), and mild hydrocortisone 1% suppositories/creams (strictly capped at 7 days). "
                "CRITICAL RED FLAGS: The pharmacist must immediately refer any patient exhibiting the ALARMS criteria: Anemia, Loss of weight, Anorexia, "
                "Recent onset in patients over 55, Melena (black tarry stool) or hematemesis, and Swallowing difficulty (dysphagia). Furthermore, any unexplained "
                "change in bowel habit persisting beyond 2 to 3 weeks in patients over 50 mandates immediate colorectal cancer screening."
            ),
            "analogy": None
        }
    ],
    "table": {
        "headers": ["Laxative Class", "Representative Agents", "Mechanism of Action", "Onset of Action", "Key Dispensing Advice & Cautions"],
        "rows": [
            ["Bulk-Forming", "Ispaghula husk, Methylcellulose", "Absorbs water, expands fecal bulk, stimulates peristalsis", "24 to 72 hours (slow)", "MUST take with 1-2 glasses of water; avoid in intestinal stenosis or bedridden"],
            ["Osmotic", "Lactulose, Macrogol (PEG 3350)", "Draws water into colon via osmotic pressure", "24 to 48 hours", "Lactulose causes initial flatulence; Macrogol is iso-osmotic and highly effective"],
            ["Stimulant", "Senna, Bisacodyl, Sodium picosulfate", "Directly stimulates myenteric plexus to increase motility", "6 to 12 hours (overnight)", "Take at bedtime; short-term use only (risk of cramping & electrolyte loss)"],
            ["Stool Softener", "Docusate sodium, Liquid paraffin", "Detergent action reduces surface tension, softening stool", "24 to 72 hours", "Liquid paraffin impairs fat-soluble vitamin absorption; avoid long-term use"]
        ]
    },
    "checklist": [
        "Antacid Balance: Magnesium (laxative) + Aluminum (constipating) = bowel neutrality.",
        "Alginate Raft: Floats physically on top of gastric juice to block esophageal acid reflux.",
        "OTC PPI Limit: Omeprazole 20mg capped at maximum 14 consecutive days without medical review.",
        "Diarrhea Rule: ORS is mandatory; Loperamide is contraindicated in children < 12 and bloody dysentery.",
        "ALARMS Red Flags: Anemia, Loss of weight, Anorexia, Age > 55, Melena/hematemesis, Swallowing difficulty."
    ],
    "questions": [
        {
            "q": "Why are Magnesium and Aluminum salts formulated together in compound antacid preparations?",
            "options": [
                "A. Aluminum acts as a systemic antibiotic while magnesium provides analgesia",
                "B. Magnesium salts exert an osmotic laxative effect, counteracting the constipating effect of aluminum salts",
                "C. To prevent the rapid enzymatic degradation of gastric pepsin",
                "D. To convert gastric hydrochloric acid into insoluble calcium carbonate"
            ],
            "answer": "B — Magnesium counteracts the constipating effect of aluminum to maintain bowel neutrality.",
            "explanation": "Magnesium hydroxide causes osmotic diarrhea, whereas aluminum hydroxide relaxes intestinal smooth muscle causing constipation. Combining them cancels out their respective bowel effects."
        },
        {
            "q": "Which patient scenario represents an absolute contraindication to the OTC dispensing of Loperamide for acute diarrhea?",
            "options": [
                "A. A 28-year-old traveler with watery diarrhea and no fever",
                "B. A 45-year-old office worker with mild diarrhea following dietary indiscretion",
                "C. A 7-year-old child presenting with acute fever, abdominal cramps, and stools containing gross blood and mucus",
                "D. A 60-year-old patient with mild loose stools after antibiotic cessation"
            ],
            "answer": "C — A 7-year-old child with acute fever and bloody, mucoid stools.",
            "explanation": "Loperamide is strictly contraindicated in children under 12 years and in patients with invasive bacterial dysentery (bloody stools and fever), as suppressing peristalsis retains toxic pathogens and risks toxic megacolon."
        }
    ]
}


COMMUNITY_HEADACHE_MODULE = {
    "what_is_this_about": (
        "This critical clinical neurology module covers the community pharmacy assessment, differential diagnosis, and management "
        "of Primary and Secondary Headaches. It contrasts the clinical features of Tension-Type Headache (TTH), Migraine, Cluster Headache, "
        "and Medication Overuse Headache (MOH). The pharmacology of simple analgesics, combination products, and OTC Triptans (Sumatriptan 50 mg) "
        "is detailed, alongside life-saving 'Red Flag' symptoms that signal catastrophic intracranial emergencies (subarachnoid hemorrhage, meningitis, "
        "giant cell arteritis, and raised intracranial pressure)."
    ),
    "definitions": [
        ("Tension-Type Headache (TTH)", "The most prevalent primary headache disorder, presenting as a bilateral, dull, non-pulsatile, band-like tightening of mild-to-moderate intensity, unaffected by routine physical activity."),
        ("Migraine", "A neurovascular headache disorder characterized by recurrent attacks of unilateral, pulsating/throbbing pain of moderate-to-severe intensity, aggravated by movement, and associated with nausea, vomiting, photophobia, and phonophobia."),
        ("Migraine Aura", "Transient, fully reversible focal neurological symptoms (most commonly visual: scintillating scotoma, fortification spectra, flashing zig-zag lines) lasting 5 to 60 minutes preceding headache onset in 20-30% of patients."),
        ("Cluster Headache", "A severe trigeminal autonomic cephalalgia causing excruciating, strictly unilateral periorbital or temporal pain lasting 15-180 minutes, associated with ipsilateral lacrimation, conjunctival injection, nasal congestion, and restlessness."),
        ("Medication Overuse Headache (MOH)", "A refractory chronic daily headache developing from regular analgesic overuse (simple analgesics >= 15 days/month, or opioids/triptans >= 10 days/month for > 3 months) in patients with pre-existing headache."),
        ("Thunderclap Headache", "A hyperacute headache reaching peak, excruciating intensity within seconds to one minute ('struck on the back of the head with a brick'), pathognomonic for Subarachnoid Hemorrhage until proven otherwise."),
        ("Giant Cell (Temporal) Arteritis", "A vasculitis of medium- and large-sized arteries in patients over 50 years, causing temporal headache, scalp tenderness, jaw claudication, and irreversible ischemic visual loss; mandates emergency high-dose corticosteroids.")
    ],
    "sections": [
        {
            "heading": "1. Tension-Type Headache vs Migraine Presentation",
            "slide_ref": "Pages 1-5",
            "body": (
                "Accurate clinical triage hinges on distinguishing TTH from Migraine. Tension-type headache presents with bilateral, diffuse squeezing pressure "
                "('like a tight vise or rubber band around the head'), lacks gastrointestinal symptoms, and allows normal daily activity. "
                "In contrast, migraine is typically unilateral, pulsating or throbbing, disabling, worsened by routine physical activity (walking, climbing stairs), "
                "and accompanied by nausea and marked sensitivity to both light (photophobia) and sound (phonophobia). Migraine aura occurs in ~25% of patients, "
                "involving visual disturbances (zig-zags, scintillating scotomas) evolving over 5 to 60 minutes prior to head pain."
            ),
            "analogy": "A tension headache is like wearing an uncomfortably tight swimming cap all day; a migraine is like an angry construction worker operating a pneumatic jackhammer directly inside one hemisphere of your skull while shining a bright flashlight in your eyes."
        },
        {
            "heading": "2. Analgesic Selection & The OTC Triptan Protocol",
            "slide_ref": "Pages 6-9",
            "body": (
                "First-line therapy for acute mild-to-moderate episodes consists of Paracetamol (1000 mg up to 4 times daily) or oral NSAIDs (Ibuprofen 400 mg "
                "up to 3 times daily with food). For migraineurs, soluble or effervescent formulations accelerate gastric absorption during migraine-induced "
                "gastric stasis. For established, pre-diagnosed migraine, OTC Sumatriptan 50 mg is available as a Pharmacy (P) medicine for adults aged 18 to 65. "
                "Sumatriptan acts as a selective 5-HT1B/1D serotonin receptor agonist, causing vasoconstriction of dilated meningeal vessels and inhibiting "
                "trigeminal neuropeptide release. CRITICAL CONTRAINDICATIONS: Sumatriptan is strictly contraindicated in patients with coronary heart disease, "
                "previous myocardial infarction, uncontrolled hypertension, history of stroke/TIA, or peripheral vascular disease due to coronary vasoconstriction risks."
            ),
            "analogy": None
        },
        {
            "heading": "3. Medication Overuse Headache (Rebound Headache)",
            "slide_ref": "Pages 10-12",
            "body": (
                "Medication Overuse Headache (MOH) is an insidious iatrogenic condition that develops when patients chronically take analgesics for frequent headaches. "
                "Diagnostic criteria: Chronic headache occurring on 15 or more days per month for over 3 months, resulting from regular use of paracetamol/NSAIDs on >= 15 days/month, "
                "or triptans, opioids, or combination analgesics on >= 10 days/month. The mechanism involves central sensitization and downregulation of antinociceptive "
                "endogenous pathways. Management requires complete and abrupt cessation of the offending analgesic. The pharmacist must forewarn the patient that headache "
                "symptoms will worsen substantially (rebound phase) for 7 to 14 days before clinical recovery begins."
            ),
            "analogy": "MOH is like drinking saltwater to quench your thirst: each glass gives a few minutes of temporary wetness, but the salt makes the underlying dehydration worse, driving you to drink more and more."
        },
        {
            "heading": "4. Life-Threatening Headache Red Flags (Emergency Referral)",
            "slide_ref": "Pages 13-16",
            "body": (
                "The community pharmacist must recognize critical danger signs requiring immediate emergency hospital transfer: "
                "(1) Thunderclap headache: explosive onset reaching maximal severity within 60 seconds (Subarachnoid Hemorrhage from ruptured aneurysm). "
                "(2) Meningism: fever, neck stiffness (nuchal rigidity), photophobia, confusion, and a non-blanching petechial purpuric rash (Bacterial Meningitis). "
                "(3) Temporal Arteritis: new-onset unilateral temporal pain in patients over 50 with scalp tenderness (pain when combing hair) and jaw claudication "
                "(pain chewing food), risking bilateral blindness. (4) Raised Intracranial Pressure (Space-Occupying Lesion): headache waking patient from sleep, "
                "worse on coughing, sneezing, or bending forwards, or associated with unexplained projectile vomiting and progressive neurological deficit."
            ),
            "analogy": None
        }
    ],
    "table": {
        "headers": ["Headache Type", "Location & Quality", "Severity & Impact", "Associated Features", "First-Line OTC / Pharmacist Action"],
        "rows": [
            ["Tension-Type (TTH)", "Bilateral, band-like, non-throbbing pressure", "Mild to moderate; does not prevent activity", "No nausea; may have mild photophobia OR phonophobia", "Paracetamol 1000mg, Ibuprofen 400mg; stress reduction"],
            ["Migraine", "Unilateral, pulsating, throbbing ache", "Moderate to severe; aggravated by walking/climbing stairs", "Nausea, vomiting, photophobia AND phonophobia; +/- aura", "Soluble NSAIDs / Paracetamol; OTC Sumatriptan 50mg (if diagnosed)"],
            ["Cluster Headache", "Strictly unilateral, periorbital/temporal stabbing", "Excruciating, suicidal intensity; patient restless/pacing", "Ipsilateral eye tearing, red conjunctiva, ptosis, runny nose", "IMMEDIATE GP referral (requires high-flow O2 + subcutaneous triptan)"],
            ["Medication Overuse (MOH)", "Diffuse, daily, dull constant background ache", "Variable; present upon awakening every morning", "History of taking pain relievers >= 10-15 days/month", "Abrupt withdrawal of analgesics; prepare patient for 2-week rebound"]
        ]
    },
    "checklist": [
        "TTH vs Migraine: TTH is bilateral and non-pulsatile; Migraine is unilateral, throbbing, and disabling with nausea.",
        "Sumatriptan 50mg Rule: Approved for diagnosed migraine (18-65 yo); CONTRAINDICATED in ischemic heart disease & hypertension.",
        "MOH Hazard: Painkillers taken >= 10-15 days/month create chronic daily rebound headaches; cure requires withdrawal.",
        "Thunderclap Red Flag: Instant maximal pain ('worst headache of life') = Subarachnoid Hemorrhage (Call Emergency).",
        "Temporal Arteritis: New headache in > 50 yo + tender scalp + jaw claudication = risk of irreversible blindness."
    ],
    "questions": [
        {
            "q": "A 42-year-old patient with pre-diagnosed migraine requests OTC Sumatriptan 50 mg. Which comorbid condition represents an absolute contraindication to dispensing this medication?",
            "options": [
                "A. Well-controlled allergic rhinitis treated with cetirizine",
                "B. Mild tension headache three months ago",
                "C. Documented ischemic coronary heart disease and previous myocardial infarction",
                "D. Uncomplicated gastroesophageal reflux disease"
            ],
            "answer": "C — Documented ischemic coronary heart disease and previous myocardial infarction.",
            "explanation": "Sumatriptan stimulates 5-HT1B/1D receptors, causing vasoconstriction. In patients with ischemic heart disease or uncontrolled hypertension, it can induce severe coronary vasospasm and acute myocardial infarction."
        },
        {
            "q": "What is the defining clinical characteristic of a 'Thunderclap' headache that mandates immediate emergency transfer to a neurosurgical unit?",
            "options": [
                "A. A mild bilateral ache that gradually worsens over several weeks",
                "B. Explosive, excruciating pain reaching maximal intensity within seconds to one minute",
                "C. Headache occurring only on weekend mornings after sleeping late",
                "D. A tickly sensation behind the nasal bridge relieved by steam inhalation"
            ],
            "answer": "B — Explosive, excruciating pain reaching maximal intensity within seconds to one minute.",
            "explanation": "A thunderclap headache reaches peak, catastrophic intensity in less than 60 seconds, which is classic for a subarachnoid hemorrhage resulting from a ruptured intracranial berry aneurysm."
        }
    ]
}


COMMUNITY_MSK_MODULE = {
    "what_is_this_about": (
        "This musculoskeletal module provides practical clinical guidance on the community pharmacy assessment and management "
        "of Acute Soft Tissue Injuries (Sprains and Strains), Back Pain, and Joint Disorders. The lecture establishes the distinction "
        "between ligament sprains and muscle/tendon strains, the step-by-step application of the PRICE protocol during the acute inflammatory window, "
        "the avoidance of HARM interventions in the first 72 hours, oral versus topical NSAID pharmacology, counter-irritants, and red flag screening "
        "for fractures, septic arthritis, and cauda equina syndrome."
    ),
    "definitions": [
        ("Sprain", "An acute traumatic injury involving stretching or tearing of a ligament (the fibrous tissue connecting bone to bone), most commonly the anterior talofibular ligament in an inverted ankle."),
        ("Strain", "An acute injury involving stretching or tearing of muscle fibers or tendons (the tissue connecting muscle to bone), frequently occurring in the hamstrings, quadriceps, or lumbar paraspinal muscles."),
        ("PRICE Protocol", "Evidence-based acute injury management mnemonic applied during the first 48 to 72 hours: Protect, Rest, Ice, Compression, Elevation."),
        ("HARM Mnemonic", "Dangerous interventions that must be strictly avoided during the first 48 to 72 hours of acute injury: Heat, Alcohol, Running/exercise, Massage."),
        ("Topical NSAIDs", "Formulations (Diclofenac gel, Ketoprofen, Ibuprofen gel) that penetrate cutaneous layers into underlying muscle and synovial tissue, providing targeted anti-inflammatory action with minimal systemic absorption (< 5-10%)."),
        ("Counter-Irritants (Rubefacients)", "Topical agents (Methyl salicylate, Menthol, Capsaicin) that induce mild cutaneous hyperemia and sensory nerve stimulation to distract central perception from deeper musculoskeletal pain."),
        ("Cauda Equina Syndrome", "A spinal neurological emergency caused by massive central lumbar disc herniation compressing the lumbosacral nerve roots, presenting with saddle anesthesia, bilateral leg weakness, and urinary/fecal incontinence.")
    ],
    "sections": [
        {
            "heading": "1. Sprains, Strains, & Acute Injury Pathophysiology",
            "slide_ref": "Pages 1-3",
            "body": (
                "Acute soft tissue injuries are exceptionally common in community pharmacy consultations. Sprains result from sudden joint twists that overstretch "
                "supporting ligaments, producing localized joint tenderness, rapid swelling, and ecchymosis (bruising). Strains occur when a muscle contracture exceeds "
                "its mechanical tensile strength, producing localized muscular spasm, tenderness, and weakness. Tissue disruption releases prostaglandins, "
                "bradykinin, and histamine, increasing vascular permeability and edema. Initial therapy aims to limit internal hematoma expansion and control pain "
                "without completely abolishing the physiological repair cascade."
            ),
            "analogy": "A ligament sprain is like overstretching an internal rope holding a tent pole in place; a muscle strain is like tearing the threads of the elastic fabric inside the tent wall itself."
        },
        {
            "heading": "2. The PRICE Protocol vs Avoiding HARM",
            "slide_ref": "Pages 4-6",
            "body": (
                "The PRICE protocol is applied immediately for 48 to 72 hours post-injury: (1) Protect: Immobilize with a splint or brace. (2) Rest: Minimize weight-bearing "
                "for 24-48 hours. (3) Ice: Apply cold packs wrapped in a damp towel for 10-20 minutes every 2 to 3 hours (never apply bare ice directly to skin to prevent "
                "cold thermal injury/frostbite). (4) Compress: Apply a supportive elastic tubular bandage from distal to proximal, checking peripheral toes/fingers for cyanosis or numbness. "
                "(5) Elevate: Maintain the injured limb above heart level to facilitate gravitational lymphatic drainage. "
                "CRITICAL WARNING — AVOID HARM: During the first 72 hours, the patient must strictly avoid: Heat (hot baths/heat rubs dilate vessels and increase swelling), "
                "Alcohol (increases bleeding and impairs motor coordination), Running/exercise (aggravates tissue tears), and Massage (dislodges clotting hematomas)."
            ),
            "analogy": "Applying heat or massage in the first 48 hours is like opening the floodgates of a damaged dam: it rushes massive gallons of extra blood and fluid into the torn tissue, doubling the swelling and recovery time."
        },
        {
            "heading": "3. Analgesic Selection: Oral vs Topical NSAIDs",
            "slide_ref": "Pages 7-8",
            "body": (
                "Paracetamol (1000 mg up to 4 times daily) represents safe first-line analgesia. Oral NSAIDs (Ibuprofen 400 mg 3 times daily) inhibit COX-1/COX-2 enzymes, "
                "reducing inflammatory prostaglandin synthesis. However, routine early oral NSAID use in the first 48 hours is controversial because acute prostaglandins "
                "are necessary for initial muscle cell regeneration. Furthermore, oral NSAIDs carry significant risks: peptic ulceration, gastrointestinal bleeding, "
                "exacerbation of asthma (bronchospasm via leukotriene shunting), fluid retention, and worsening of hypertension and renal impairment. "
                "Topical NSAIDs (Diclofenac gel 1-2%, Ibuprofen gel) achieve therapeutic synovial and muscle concentrations while delivering < 5-10% of systemic blood levels, "
                "making them the preferred choice for elderly patients or those with gastrointestinal and cardiovascular sensitivities."
            ),
            "analogy": None
        },
        {
            "heading": "4. Musculoskeletal Red Flags (Urgent Referral)",
            "slide_ref": "Pages 8-9",
            "body": (
                "Immediate medical referral is required in any of the following clinical situations: (1) Inability to bear weight immediately and take 4 steps "
                "(Ottawa Ankle Rules: suspect bone fracture). (2) Severe visible bone deformity, point tenderness over bony malleoli, or audible bony crepitus. "
                "(3) Neurovascular compromise: numbness, tingling, paresthesia, loss of peripheral pulses, or a cold, pale extremity. (4) Hot, red, severely swollen joint "
                "with fever and rigors (Septic Arthritis — a medical emergency requiring urgent joint aspiration and IV antibiotics). "
                "(5) Lower back pain presenting with Cauda Equina Syndrome: numbness around buttocks/perineum ('saddle anesthesia'), sudden loss of bowel or bladder control, "
                "or progressive weakness in both legs (mandates emergency spinal decompression within 24 hours to prevent permanent paralysis)."
            ),
            "analogy": None
        }
    ],
    "table": {
        "headers": ["Parameter", "PRICE Component", "Clinical Execution Rule", "HARM Action to AVOID", "Consequence of Violating Rule"],
        "rows": [
            ["P", "Protect", "Apply splint, support, or firm footwear", "Premature return to impact sports", "Secondary structural injury & tendon rupture"],
            ["R", "Rest", "Cease weight-bearing for initial 24-48 hours", "Running / high-impact exercise", "Exacerbation of muscle fiber disruption"],
            ["I", "Ice (Cryotherapy)", "10-20 min every 2-3 hours; wrap in damp towel", "Heat packs, hot baths, sauna", "Heat causes vasodilation, swelling, & hematoma expansion"],
            ["C", "Compression", "Elastic tubular bandage applied distal to proximal", "Overly tight non-elastic binding", "Ischemia, numbness, & peripheral venous thrombosis"],
            ["E", "Elevation", "Keep injured limb supported ABOVE heart level", "Deep tissue vigorous massage", "Massage breaks fragile fibrin clots, restarting internal bleeding"]
        ]
    },
    "checklist": [
        "Sprain vs Strain: Sprains damage ligaments (bone-to-bone); Strains damage muscle fibers or tendons.",
        "PRICE Protocol: Protect, Rest, Ice (wrapped, 10-20 min), Compress, Elevate (above heart level).",
        "Avoid HARM: Heat, Alcohol, Running, Massage strictly avoided for first 48-72 hours post-injury.",
        "Topical NSAIDs: Diclofenac/Ibuprofen gels offer high tissue levels with < 10% systemic absorption (safer for stomach/heart).",
        "Spinal Emergency: Low back pain + saddle anesthesia + urinary retention/incontinence = Cauda Equina Syndrome."
    ],
    "questions": [
        {
            "q": "Why is the application of hot packs or vigorous massage strictly prohibited (the 'H' and 'M' in HARM) during the first 48 to 72 hours of an acute ankle sprain?",
            "options": [
                "A. Heat and massage inactivate oral paracetamol via thermal skin breakdown",
                "B. They induce local vasodilation and disrupt fragile clotting hematomas, significantly increasing tissue bleeding and swelling",
                "C. They transform normal muscle fibers into fibrous bone spurs",
                "D. Heat induces immediate acute tendon calcification"
            ],
            "answer": "B — They induce local vasodilation and disrupt fragile clotting hematomas, increasing bleeding and swelling.",
            "explanation": "During the acute inflammatory stage (first 48-72 hours), heat dilates blood vessels and vigorous massage breaks newly formed fibrin clots, aggravating internal bleeding, edema, and secondary tissue damage."
        },
        {
            "q": "A patient with acute lower back pain reports numbness around the groin and buttocks ('saddle anesthesia') and difficulty controlling urination. What action must the pharmacist take?",
            "options": [
                "A. Dispense topical diclofenac gel and advise bed rest for 7 days",
                "B. Immediately refer the patient to the nearest hospital emergency department for suspected Cauda Equina Syndrome",
                "C. Recommend gentle core stretching exercises twice daily",
                "D. Dispense a bulk-forming laxative to treat the constipation"
            ],
            "answer": "B — Immediately refer to hospital emergency department for suspected Cauda Equina Syndrome.",
            "explanation": "Saddle anesthesia combined with bladder dysfunction is pathognomonic for Cauda Equina Syndrome, a neurosurgical emergency requiring immediate surgical decompression to prevent permanent fecal/urinary incontinence and lower limb paralysis."
        }
    ]
}


COMMUNITY_ACNE_MODULE = {
    "what_is_this_about": (
        "This dermatology module analyzes the pathophysiology, clinical staging, OTC management, and counseling protocols "
        "for Acne Vulgaris in community pharmacy practice. The four underlying etiologic factors (follicular hyperkeratinization, excess sebum, "
        "Cutibacterium acnes colonization, and inflammation) are explained alongside lesion morphologies (open vs closed comedones, papules, pustules, cysts). "
        "The module details the pharmacology, application step-up technique, and bleaching counseling for Benzoyl Peroxide (BPO), the role of Salicylic Acid "
        "and topical Adapalene, systemic POM referral pathways (oral tetracyclines, isotretinoin), and red flags indicating severe or secondary acne."
    ),
    "definitions": [
        ("Acne Vulgaris", "A chronic inflammatory disorder of the pilosebaceous unit characterized by comedones, papules, pustules, and in severe cases nodules and pseudocysts."),
        ("Microcomedone", "The initial, subclinical precursor lesion of acne formed by follicular hyperkeratinization trapping sebum inside the infundibulum."),
        ("Open Comedone (Blackhead)", "A non-inflammatory comedone with a wide, patent follicular orifice; the dark color results from oxidation of compacted melanin granules, NOT trapped dirt."),
        ("Closed Comedone (Whitehead)", "A non-inflammatory comedone with a microscopic, blocked follicular opening, appearing as a small, pale, elevated flesh-colored papule."),
        ("Cutibacterium acnes", "An anaerobic, aerotolerant Gram-positive diphtheroid bacterium normally resident in follicles that proliferates in lipid-rich sebum, hydrolyzing triglycerides into irritating free fatty acids."),
        ("Benzoyl Peroxide (BPO)", "A first-line topical antimicrobial, keratolytic, and comedolytic agent that decomposes in skin to release reactive oxygen free radicals, killing C. acnes with ZERO risk of bacterial resistance."),
        ("Salicylic Acid", "A lipophilic beta-hydroxy acid (BHA) that penetrates sebum-filled pilosebaceous units, breaking desmosomal cell junctions to shed hyperkeratotic follicular plugs.")
    ],
    "sections": [
        {
            "heading": "1. Pathogenesis: The Four Pillars of Acne Vulgaris",
            "slide_ref": "Pages 1-3",
            "body": (
                "Acne vulgaris is driven by four interrelated pathogenic mechanisms: (1) Follicular epidermal hyperkeratinization: Abnormal cohesion of desquamated "
                "ductal keratinocytes produces an obstructive keratin plug (microcomedone). (2) Androgen-mediated sebum overproduction: Endogenous androgens (DHT) "
                "stimulate sebaceous gland hypertrophy and excessive sebum secretion during puberty. (3) Cutibacterium acnes proliferation: The lipophilic, anaerobic "
                "environment promotes excessive colonization of C. acnes within the sebum-filled follicle. (4) Inflammation: C. acnes produces lipases and chemotactic factors "
                "that recruit neutrophils and activate toll-like receptor 2 (TLR-2), triggering pro-inflammatory cytokine release and follicular wall rupture into the dermis."
            ),
            "analogy": "Acne formation is like a kitchen sink pipe getting blocked: excess grease (sebum) combines with hair and food scraps (dead keratinocytes) to clog the drain (follicle); bacteria feast on the stagnant grease, multiplying until the pipe bursts and floods surrounding walls (inflammation)."
        },
        {
            "heading": "2. Comedones vs Inflammatory Lesions",
            "slide_ref": "Pages 3-5",
            "body": (
                "Lesions are categorized into non-inflammatory and inflammatory: Non-inflammatory lesions comprise Open Comedones (blackheads) and Closed Comedones (whiteheads). "
                "CRITICAL PATIENT COUNSELING FACT: Patients frequently believe blackheads are caused by poor hygiene and dirt. The pharmacist must clarify that the dark plug "
                "is oxidized melanin within the dilated follicular pore; aggressive scrubbing damages the epidermal barrier and aggravates inflammation. "
                "Inflammatory lesions evolve when closed comedones rupture into surrounding dermal tissue, producing erythematous papules, pus-filled pustules, "
                "deep painful nodules, and fluctuant cysts with high propensity for permanent scarring and post-inflammatory hyperpigmentation."
            ),
            "analogy": None
        },
        {
            "heading": "3. Benzoyl Peroxide (BPO) Pharmacology & Counseling",
            "slide_ref": "Pages 5-7",
            "body": (
                "Benzoyl Peroxide (2.5%, 5%, 10%) represents the gold-standard OTC therapeutic agent. Upon cutaneous penetration, BPO decomposes to generate highly reactive "
                "oxygen species (free radicals) that oxidize bacterial cellular proteins, eliminating C. acnes. Because of this non-specific chemical mechanism, "
                "C. ACNES NEVER DEVELOPS RESISTANCE TO BENZOYL PEROXIDE, making it superior to topical antibiotics. Furthermore, BPO exerts potent comedolytic and mild "
                "sebostatic actions. Dosing protocol: Initiate with 2.5% or 5% water-based gel applied thinly once daily at night, gradually stepping up to twice daily. "
                "ESSENTIAL COUNSELING PEARLS: (1) Forewarn that mild skin irritation, peeling, and erythema are expected in the first 1-2 weeks; (2) Use sunscreen due to photosensitivity; "
                "(3) CRITICAL WARNING: Benzoyl peroxide oxidizes and PERMANENTLY BLEACHES hair, towels, pillowcases, and clothing. Wash hands immediately after application."
            ),
            "analogy": "Benzoyl peroxide works like an oxygen fire grenade inside the anaerobic bunker of the follicle: it floods the chamber with oxygen, instantly wiping out the bacteria without needing an antibiotic key that bacteria could evolve a lock against."
        },
        {
            "heading": "4. Salicylic Acid, Adapalene, & Referral Criteria",
            "slide_ref": "Pages 7-9",
            "body": (
                "Salicylic acid (0.5%-2%) is a lipophilic beta-hydroxy acid that dissolves intercellular lipids, exfoliating comedonal plugs. "
                "Topical Adapalene 0.1% gel (third-generation retinoid, OTC in many regions) binds nuclear retinoic acid receptors, normalizing epidermal differentiation "
                "and downregulating inflammation. URGENT REFERRAL TO A DERMATOLOGIST IS MANDATORY WHEN: (1) Severe nodulocystic or conglobate acne with scarring; "
                "(2) Failure to achieve clinical improvement after 8 to 12 weeks of compliant OTC therapy; (3) Significant psychological distress, depression, or social withdrawal; "
                "(4) Suspected drug-induced acne (systemic corticosteroids, lithium, phenytoin, androgens/anabolic steroids); (5) Acne Rosacea (flushing, telangiectasia, erythema, "
                "and ABSENCE of comedones — topical steroids and harsh acne washes are strictly contraindicated in rosacea)."
            ),
            "analogy": None
        }
    ],
    "table": {
        "headers": ["Active Ingredient", "Primary Mechanism", "Target Lesions", "Bacterial Resistance Risk", "Critical Patient Counseling Pearls"],
        "rows": [
            ["Benzoyl Peroxide (BPO)", "Generates free radicals; bactericidal & comedolytic", "Inflammatory papules & comedones", "ZERO (chemical oxidation mechanism)", "Bleaches fabrics, towels, & hair; start low (2.5-5%) at bedtime; expect initial peeling"],
            ["Salicylic Acid (0.5-2%)", "Lipophilic keratolytic; sheds ductal plugs", "Open & closed comedones (blackheads)", "ZERO", "Ideal for oily comedonal skin; mild stinging; use daily cleanser"],
            ["Adapalene 0.1% Gel", "Topical retinoid; normalizes keratinization", "Comedones & mild-to-moderate inflammatory", "ZERO", "Apply pea-sized amount at night; causes photosensitivity (wear SPF); teratogenic caution"],
            ["Topical Antibiotic (Clindamycin)", "Bacterial protein synthesis inhibitor (50S)", "Inflammatory pustules & papules", "HIGH when used alone", "MUST be combined with Benzoyl Peroxide to prevent emergence of resistant strains"]
        ]
    },
    "checklist": [
        "Four Causes: Follicular hyperkeratinization + excess sebum + Cutibacterium acnes + inflammation.",
        "Blackhead Truth: Dark color is oxidized melanin, NOT trapped dirt; do NOT scrub vigorously.",
        "BPO Supremacy: Kills C. acnes via free radicals with ZERO resistance; bleaches fabrics and hair.",
        "Topical Antibiotic Rule: Never use topical antibiotics alone; always co-prescribe Benzoyl Peroxide to prevent resistance.",
        "Referral Criteria: Severe cystic acne, scarring, failed OTC after 8-12 weeks, or suspected steroid-induced acne."
    ],
    "questions": [
        {
            "q": "Why does Cutibacterium acnes NEVER develop resistance to Benzoyl Peroxide despite decades of clinical use?",
            "options": [
                "A. Benzoyl peroxide stimulates host antibody production against bacterial pili",
                "B. It acts via a non-specific chemical oxidation mechanism, releasing reactive oxygen free radicals that destroy bacterial proteins",
                "C. It binds specifically to the bacterial 30S ribosomal subunit",
                "D. It is permanently incorporated into bacterial plasmid DNA"
            ],
            "answer": "B — It releases reactive oxygen free radicals that chemically destroy bacterial proteins.",
            "explanation": "Benzoyl peroxide releases free radical oxygen species upon decomposition, killing C. acnes through non-specific lethal oxidation. Bacteria cannot develop genetic resistance to this broad chemical mechanism."
        },
        {
            "q": "What essential counseling point must the community pharmacist provide to a patient starting Benzoyl Peroxide gel for facial acne?",
            "options": [
                "A. The medication must be swallowed immediately after meals with warm milk",
                "B. The gel will bleach and discolor hair, colored towels, pillowcases, and clothing",
                "C. It will completely cure all acne lesions within 24 hours of the first application",
                "D. It should only be applied to completely healthy, unaffected skin areas"
            ],
            "answer": "B — The gel will bleach and discolor hair, colored towels, pillowcases, and clothing.",
            "explanation": "Benzoyl peroxide is a potent oxidizing and bleaching agent. Patients must be warned that contact with hair, colored towels, clothing, or bed linens will result in permanent bleaching."
        }
    ]
}


COMMUNITY_ECZEMA_MODULE = {
    "what_is_this_about": (
        "This dual dermatological study guide covers the community pharmacy management of Atopic Eczema / Dermatitis and Athlete's Foot (Tinea Pedis). "
        "Part A explores the epidermal barrier defect, filaggrin mutations, the itch-scratch cycle, the paramount role of regular emollient therapy, "
        "and the strict OTC regulations for topical Hydrocortisone 1% (including the Finger-Tip Unit concept and contraindications on the face). "
        "Part B examines dermatophyte biology, clinical presentation of Tinea Pedis, fungicidal (Terbinafine) versus fungistatic (Azoles) pharmacotherapy, "
        "essential foot hygiene counseling, and high-risk referral protocols for diabetic patients and fungal nail involvement."
    ),
    "definitions": [
        ("Atopic Eczema (Dermatitis)", "A chronic, relapsing, pruritic inflammatory skin disorder associated with epidermal skin barrier dysfunction, immune hyperreactivity, and atopic diathesis (asthma, allergic rhinitis)."),
        ("Filaggrin", "An essential epidermal structural protein whose mutation impairs stratum corneum moisture retention and lipid barrier integrity, leading to transepidermal water loss (TEWL)."),
        ("Emollients", "Occlusive, humectant, and emollient vehicles (ointments, creams, lotions) that restore epidermal barrier integrity, hydrate dry skin, and reduce flare frequency."),
        ("Finger-Tip Unit (FTU)", "The amount of topical cream or ointment expressed from a 5mm nozzle tube onto the terminal phalanx of an adult index finger (~0.5 g), sufficient to cover two adult palms."),
        ("Athlete's Foot (Tinea Pedis)", "A superficial fungal infection of the foot epidermis caused by dermatophytes (Trichophyton rubrum, Trichophyton mentagrophytes, Epidermophyton floccosum)."),
        ("Terbinafine", "An allylamine antifungal that selectively inhibits fungal squalene epoxidase; it is fungicidal, achieving clinical cure with a short 1- to 2-week course."),
        ("Diabetic Foot Ulcer Risk", "High risk in diabetes: peripheral neuropathy (loss of protective sensation) and microvascular disease mean minor fungal cracks can progress to severe limb-threatening deep tissue infections.")
    ],
    "sections": [
        {
            "heading": "1. Atopic Eczema: Barrier Dysfunction & Distribution",
            "slide_ref": "Pages 1-4",
            "body": (
                "Atopic dermatitis is characterized by intense pruritus, erythema, dryness, and lichenification (thickening of skin with exaggerated markings "
                "from chronic scratching). It stems from loss-of-function mutations in the filaggrin gene, compromising the lipid matrix of the stratum corneum. "
                "Environmental allergens and irritants penetrate the defective barrier, triggering a Th2 inflammatory cascade ('the itch that rashes'). "
                "Anatomical distribution varies by age: In infants (< 2 years), lesions predominate on the cheeks, scalp, and extensor surfaces of limbs; "
                "in older children and adults, it localizes characteristically to flexural creases (antecubital and popliteal fossae, neck, wrists, and ankles)."
            ),
            "analogy": "Healthy skin is like a sturdy brick-and-mortar wall that keeps moisture inside and intruders outside; atopic eczema is like a wall where the mortar has crumbled away, allowing moisture to evaporate and irritants to blow straight through."
        },
        {
            "heading": "2. Emollients vs Topical Hydrocortisone 1% OTC Rules",
            "slide_ref": "Pages 4-7",
            "body": (
                "Emollients are the non-negotiable cornerstone of eczema therapy. Ointments (greasy, anhydrous) offer maximal occlusion for very dry skin; "
                "creams (oil-in-water) are preferred for daytime cosmetic acceptance. Dispensing advice: Apply generously and frequently (500 g/week for adults), "
                "smoothing gently IN THE DIRECTION OF HAIR GROWTH to avoid triggering occlusive folliculitis. Avoid tubs that harbor bacterial contamination; use pump dispensers. "
                "For acute inflammatory flares, Topical Hydrocortisone 1% (mild potency) is available OTC under strict regulatory constraints: "
                "(1) Indicated for adults and children aged 10-12 years and older; (2) Apply thinly once or twice daily for a MAXIMUM OF 7 CONSECUTIVE DAYS; "
                "(3) NEVER APPLY TO THE FACE (causes cutaneous atrophy, perioral dermatitis, telangiectasia), broken/weeping skin, eyes, or anogenital regions. "
                "Application interval: Apply emollient first, then wait 20-30 minutes before applying hydrocortisone."
            ),
            "analogy": None
        },
        {
            "heading": "3. Athlete's Foot: Clinical Presentation & Antifungals",
            "slide_ref": "Pages 8-11",
            "body": (
                "Tinea pedis thrives in warm, occluded, moist microclimates. The classic interdigital type presents with macerated, soggy white epidermis, "
                "painful erythematous fissures, scaling, and intense pruritus, most commonly located between the 4th and 5th toes. "
                "Antifungal pharmacology: (1) Terbinafine 1% (Allylamine): Fungicidal; inhibits squalene epoxidase, accumulating toxic intracellular squalene "
                "while depleting fungal cell membrane ergosterol. Requires only once or twice daily application for 1 to 2 weeks. "
                "(2) Azoles (Clotrimazole 1%, Miconazole 2%, Ketoconazole): Fungistatic; inhibit 14-alpha-demethylase. CRITICAL RULE: Azoles must be continued for "
                "1 to 2 WEEKS AFTER ALL CLINICAL SYMPTOMS DISAPPEAR to eradicate dormant fungal spores and prevent relapse."
            ),
            "analogy": "Terbinafine is like a demolition wrecking ball (fungicidal): it completely obliterates fungal walls in a quick 1-week strike; Azoles are like handcuffs (fungistatic): they stop fungi from replicating, so you must keep the handcuffs on for an extra 2 weeks until the old cells die off naturally."
        },
        {
            "heading": "4. Foot Hygiene & Diabetic Foot Red Flags",
            "slide_ref": "Pages 11-13",
            "body": (
                "Eradicating fungal dermatophytes requires rigorous hygiene: Wash feet daily with soap and dry meticulously between toes with a separate towel; "
                "wear clean cotton or wool socks (avoid synthetic fibers); change socks daily; alternate footwear every 24 hours to allow internal drying; "
                "wear sandals in public showers, gym lockers, and swimming pools. "
                "CRITICAL HIGH-RISK REFERRAL CRITERIA: (1) DIABETIC PATIENTS: Any foot lesion, interdigital crack, or maceration in a diabetic patient mandates "
                "IMMEDIATE PHYSICIAN / PODIATRY REFERRAL. Diabetic neuropathy and peripheral vascular disease convert simple athlete's foot into cellulitis, "
                "deep osteomyelitis, and gangrene. (2) Fungal nail infection (Onychomycosis): Thickened, discolored, crumbling nails cannot be penetrated by topical OTC "
                "foot creams and require systemic terbinafine or prescription nail lacquers."
            ),
            "analogy": None
        }
    ],
    "table": {
        "headers": ["Parameter", "Hydrocortisone 1% (OTC)", "Terbinafine 1% (Lamisil)", "Clotrimazole 1% / Miconazole 2%"],
        "rows": [
            ["Therapeutic Class", "Mild topical corticosteroid", "Allylamine antifungal", "Imidazole antifungal"],
            ["Mechanism of Action", "Anti-inflammatory, vasoconstrictive", "Fungicidal (inhibits squalene epoxidase)", "Fungistatic (inhibits 14-alpha-demethylase)"],
            ["Target Condition", "Acute atopic eczema flares", "Athlete's foot (Tinea pedis)", "Athlete's foot, fungal intertrigo"],
            ["Duration of Use", "MAXIMUM 7 days strictly", "1 to 2 weeks (short curative course)", "Continue 1 to 2 weeks AFTER symptoms clear"],
            ["Absolute Restriction", "NEVER use on face, broken skin, or eyes", "Avoid in children < 12 without evaluation", "Failure to continue after cure causes rapid relapse"]
        ]
    },
    "checklist": [
        "Eczema Foundation: Emollients applied liberally (500g/week) in direction of hair growth; soap substitutes.",
        "Hydrocortisone 1% OTC Rules: Max 7 days, adults and children >= 10-12 yo, NEVER apply to the face.",
        "FTU Measure: 1 Finger-Tip Unit (~0.5g) covers area of two adult hand palms; wait 20 min after emollient.",
        "Athlete's Foot Antifungals: Terbinafine is fungicidal (1-2 wk); Azoles are fungistatic (must use 2 wk after clearing).",
        "Diabetic Foot Emergency: Any interdigital cracking or rash in a diabetic patient mandates immediate medical referral."
    ],
    "questions": [
        {
            "q": "Why is the OTC dispensing of topical Hydrocortisone 1% cream strictly contraindicated for application to the face?",
            "options": [
                "A. Facial skin enzymes convert hydrocortisone into a systemic neurotoxin",
                "B. Facial skin is thin and highly susceptible to corticosteroid-induced atrophy, perioral dermatitis, telangiectasia, and rebound redness",
                "C. It permanently destroys the motor nerves of facial expression",
                "D. It triggers immediate cataract formation upon absorption through intact cheeks"
            ],
            "answer": "B — Causes corticosteroid-induced skin atrophy, telangiectasia, and perioral dermatitis.",
            "explanation": "Facial skin has high vascularity and a thin epidermis. Topical steroids applied to the face frequently trigger irreversible epidermal thinning (atrophy), visible dilated capillaries (telangiectasia), and severe perioral dermatitis."
        },
        {
            "q": "A 58-year-old patient with type 2 diabetes presents to the community pharmacy with macerated, itching, peeling skin between the 4th and 5th toes. What is the pharmacist's primary action?",
            "options": [
                "A. Dispense OTC clotrimazole cream and advise application for 4 weeks",
                "B. Immediately refer the patient to their physician or specialized diabetic foot clinic",
                "C. Recommend soaking the feet in hot soapy water for 45 minutes daily",
                "D. Dispense hydrocortisone 1% cream to relieve the intense pruritus"
            ],
            "answer": "B — Immediately refer to physician or specialized diabetic foot clinic.",
            "explanation": "Diabetic patients with any foot lesion must be referred immediately. Peripheral neuropathy and impaired vascular perfusion predispose diabetics to secondary bacterial infection, tissue necrosis, and limb-threatening diabetic foot ulcers."
        }
    ]
}


COMMUNITY_DANDRUFF_MODULE = {
    "what_is_this_about": (
        "This dermatology module reviews the pathophysiology, differential diagnosis, OTC pharmacotherapy, and counseling protocols "
        "for Dandruff (Pityriasis Capitis), Seborrheic Dermatitis, Scalp Psoriasis, Cradle Cap, and Cutaneous Warts & Verrucae. "
        "The lecture highlights the etiologic role of Malassezia furfur lipophilic yeast, the mechanism and administration technique of Ketoconazole 2% shampoo "
        "and Selenium Sulphide 2.5%, differential diagnostic criteria (Auspitz sign in psoriasis), and the safe application of keratolytic paints and cryotherapy "
        "for plantar verrucae, emphasizing strict diabetic referral."
    ),
    "definitions": [
        ("Dandruff (Pityriasis Capitis)", "A non-inflammatory, excessive shedding of unkeratinized clumps of corneocytes from the scalp, driven by sebum degradation by lipophilic yeast."),
        ("Malassezia furfur (Pityrosporum ovale)", "A dimorphic, lipophilic commensal yeast resident in sebum-rich cutaneous follicles; its lipases split sebum triglycerides into irritating free fatty acids that accelerate epidermal turnover."),
        ("Seborrheic Dermatitis", "An inflammatory extension of dandruff characterized by erythematous plaques covered with greasy, yellowish scales located on the scalp, hairline, eyebrows, nasolabial folds, and chest."),
        ("Scalp Psoriasis", "A chronic autoimmune hyperproliferative skin disease presenting with well-demarcated, thick, silvery-white scales over erythematous plaques extending beyond the hairline, accompanied by nail pitting."),
        ("Cradle Cap", "Infantile seborrheic dermatitis presenting with thick, crusty, yellowish greasy scales on the vertex of the scalp in neonates; benign and self-limiting."),
        ("Verrucae (Plantar Warts)", "Inward-growing epidermal tumors on the soles of feet caused by Human Papillomavirus (HPV), marked by pinpoint black dots (thrombosed capillaries) that disrupt normal dermatoglyphic skin lines.")
    ],
    "sections": [
        {
            "heading": "1. Dandruff Pathophysiology & Differential Diagnosis",
            "slide_ref": "Pages 1-3",
            "body": (
                "Dandruff occurs when the epidermal renewal cycle of the scalp accelerates from the normal 28 days to 10-15 days. Corneocytes are shed in visible clumps "
                "of 100-500 cells rather than single microscopic flakes. The key driver is the lipophilic yeast Malassezia furfur, which hydrolyzes sebum triglycerides into "
                "irritating oleic and free fatty acids. Differential diagnosis is clinically vital: (1) Dandruff: Non-inflammatory, fine white/gray flakes distributed "
                "throughout scalp hair without alopecia. (2) Seborrheic dermatitis: Prominent erythema, greasy yellow scales on scalp, eyebrows, and nasolabial folds. "
                "(3) Scalp Psoriasis: Thick, well-demarcated plaques covered with coarse silvery-white scales that typically cross the anterior hairline, showing punctate bleeding "
                "when scraped (Auspitz sign) and pitting of the fingernails. (4) Cradle Cap: Neonatal scalp crusts managed conservatively with olive oil and gentle brushing."
            ),
            "analogy": "Dandruff is like an overactive lawnmower on the scalp: Malassezia revs the engine into overdrive, throwing thick clumps of uncomposted grass clippings (dead skin cells) all over the lawn."
        },
        {
            "heading": "2. Medicated Shampoos: Ketoconazole & Selenium Sulphide",
            "slide_ref": "Pages 4-6",
            "body": (
                "Evidence-based OTC therapeutic shampoos include: (1) Ketoconazole 2% (Nizoral): Broad-spectrum antifungal that suppresses Malassezia by inhibiting "
                "fungal ergosterol synthesis. TREATMENT REGIMEN: Wash hair, massage shampoo into scalp, and LEAVE ON FOR 3 TO 5 MINUTES before rinsing thoroughly. "
                "Apply twice weekly for 2 to 4 weeks. PROPHYLAXIS: Once every 1 to 2 weeks to prevent recurrence. (2) Selenium Sulphide 2.5%: Exerts dual cytostatic "
                "(slows epidermal turnover) and antifungal effects. ESSENTIAL COUNSELING WARNINGS: Must be rinsed thoroughly; CAN DISCOLOR BLONDE, GRAY, OR CHEMICALLY DYED/BLEACHED HAIR; "
                "remove gold and silver jewelry before washing as it tarnishes metals. (3) Zinc Pyrithione (1-2%): Cytostatic and antibacterial, well-tolerated for maintenance. "
                "(4) Coal Tar: Antisecretory and cytostatic; strong odor, may stain blonde hair and induce photosensitivity."
            ),
            "analogy": "Leaving medicated shampoo on for 3 to 5 minutes is like letting a detergent soak into a stained shirt: if you rinse it off immediately after 5 seconds, the active ingredients go down the drain before doing any cleaning."
        },
        {
            "heading": "3. Warts and Verrucae (Plantar Warts) Biology",
            "slide_ref": "Pages 7-8",
            "body": (
                "Cutaneous warts are benign epidermal proliferations caused by Human Papillomavirus (HPV types 1, 2, 4, 27). Transmission occurs via minor epithelial micro-trauma "
                "in warm, moist communal areas (public swimming pools, communal showers). Common warts (Verruca vulgaris) appear as raised, rough, hyperkeratotic papules with a "
                "cauliflower-like surface on hands and fingers. Plantar warts (Verrucae) occur on the weight-bearing plantar surfaces of the feet; body weight flattens them into the "
                "epidermis, making walking painful ('stepping on a sharp needle or pebble'). CLINICAL DIFFERENTIATION FROM CORNS: Plantar warts exhibit pinpoint black dots "
                "(thrombosed capillary loops) and disrupt skin fingerprint lines; corns show continuous dermatoglyphic skin lines with a central hard translucent keratin core."
            ),
            "analogy": None
        },
        {
            "heading": "4. Wart OTC Treatments & The Diabetic Red Flag",
            "slide_ref": "Pages 8-10",
            "body": (
                "OTC management employs chemical keratolytics or cryotherapy: (1) Salicylic Acid Paints (15-26% +/- Lactic Acid): Step-by-step application: Soak wart in warm water "
                "for 5 minutes; gently abrade surface with a dedicated emery board/pumice stone (never share); protect surrounding healthy skin with petroleum jelly; apply paint "
                "strictly to wart surface; allow to dry and cover with plaster. Repeat daily for up to 12 WEEKS. (2) Cryotherapy (Dimethyl ether and propane - DMEP): Freezes wart tissue "
                "to -57°C, producing cellular necrosis and blister formation. "
                "CRITICAL ABSOLUTE CONTRAINDICATIONS & RED FLAGS: (1) DIABETES MELLITUS & PERIPHERAL VASCULAR DISEASE: NEVER use OTC caustic acids or cryotherapy on diabetic feet "
                "(catastrophic ulceration and amputation risk!). (2) Facial, genital, or mucosal warts: strictly require specialist medical referral. (3) Any lesion that bleeds, "
                "itches, grows rapidly, or has irregular pigmentation (must rule out malignant melanoma)."
            ),
            "analogy": None
        }
    ],
    "table": {
        "headers": ["Active Agent", "Primary Mechanism", "Clinical Indication", "Standard Dosing Regimen", "Key Counseling Warnings & Cautions"],
        "rows": [
            ["Ketoconazole 2% (Nizoral)", "Antifungal (ergosterol synthesis blockade)", "Dandruff, Seborrheic Dermatitis", "Twice weekly for 2-4 wk; then once every 1-2 wk", "MUST leave on scalp for 3-5 minutes before rinsing; avoid contact with eyes"],
            ["Selenium Sulphide 2.5%", "Cytostatic & antifungal; slows cell turnover", "Severe dandruff, seborrhea", "Twice weekly for 2 wk; then once weekly", "May discolor blonde/bleached hair; tarnish gold/silver jewelry; rinse thoroughly"],
            ["Salicylic Acid (15-26%) Paint", "High-potency keratolytic; dissolves desmosomes", "Common warts & Plantar verrucae", "Apply once daily at bedtime for up to 12 wk", "Soak & pumice first; protect surrounding skin with Vaseline; STRICTLY NO DIABETICS"],
            ["Cryotherapy (DMEP)", "Thermal necrosis (-57°C freezing)", "Isolated stubborn warts & verrucae", "Single application; repeat after 2 wk if needed", "Painful blister formation; STRICTLY CONTRAINDICATED in diabetes & facial warts"]
        ]
    },
    "checklist": [
        "Malassezia Overgrowth: Dandruff driver; Malassezia yeast splits sebum into irritating free fatty acids.",
        "Ketoconazole 2% Rule: Lather and LEAVE ON SCALP FOR 3 TO 5 MINUTES before rinsing; twice weekly for 2-4 weeks.",
        "Selenium Sulphide Warnings: Rinse thoroughly; tarnishes jewelry; discolors blonde, gray, or bleached hair.",
        "Wart vs Corn: Plantar verrucae have pinpoint black dots (thrombosed capillaries) and interrupt skin lines.",
        "Diabetic Red Flag: Diabetics must NEVER use OTC wart acids or cryotherapy on feet (risk of gangrene/amputation)."
    ],
    "questions": [
        {
            "q": "What is the mandatory clinical instruction regarding the contact time of Ketoconazole 2% shampoo during treatment for active dandruff?",
            "options": [
                "A. Rinse it out immediately within 5 seconds to avoid systemic liver toxicity",
                "B. Leave it lathered on the scalp for 3 to 5 minutes before rinsing thoroughly",
                "C. Leave the shampoo dried on the hair overnight without washing",
                "D. Apply it only to dry hair and blow-dry with high heat immediately"
            ],
            "answer": "B — Leave it lathered on the scalp for 3 to 5 minutes before rinsing thoroughly.",
            "explanation": "Ketoconazole requires 3 to 5 minutes of direct contact with the scalp to penetrate the stratum corneum and hair follicles to effectively eradicate Malassezia furfur."
        },
        {
            "q": "Which clinical feature reliably differentiates a Plantar Verruca (wart) from a hard Corn (heloma durum) on the sole of the foot?",
            "options": [
                "A. A plantar verruca has a smooth yellow center and skin lines pass uninterrupted across it",
                "B. A plantar verruca displays pinpoint black dots (thrombosed capillaries) and interrupts normal skin fingerprint lines",
                "C. A corn always bleeds profusely upon light touch",
                "D. Plantar verrucae only occur on the fingernails"
            ],
            "answer": "B — Displays pinpoint black dots (thrombosed capillaries) and interrupts normal skin lines.",
            "explanation": "Plantar warts disrupt dermatoglyphic skin lines and show pathognomonic pinpoint black dots caused by thrombosed capillary loops, whereas corns have continuous skin lines and a hard central keratin core."
        }
    ]
}

# Module registry mapping chapter keys/names to their study modules
COMMUNITY_MODULES = {
    "intro": COMMUNITY_INTRO_MODULE,
    "respiratory": COMMUNITY_RESPIRATORY_MODULE,
    "gi": COMMUNITY_GI_MODULE,
    "headache": COMMUNITY_HEADACHE_MODULE,
    "msk": COMMUNITY_MSK_MODULE,
    "acne": COMMUNITY_ACNE_MODULE,
    "eczema": COMMUNITY_ECZEMA_MODULE,
    "dandruff": COMMUNITY_DANDRUFF_MODULE,
}
