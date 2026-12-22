# CounterBridge accuracy loop — measured 2026-12-23

Method: generate avatar clip for each counter phrase (slg.3.md), translate
the clip back (iris.5.glance), compare text. This measures our phrase
wording + recognition roundtrip on avatar signing — it does **not** measure
human-signer accuracy, and we never claim it does. Total burn this pass:
~1.34 credits of 400 (19 generations, 22 translations, every call logged).

## Round 1 — original quick phrases (no context hint)

| Phrase | Read back as | Similarity | Confidence |
|---|---|---|---|
| Hello, how can I help you? | Hello! How can I help you? | 1.00 | 0.51 |
| Please wait here. I will check for you. | Please wait here. I'll check for you. | 0.96 | 0.86 |
| What name is the order under? | What's the name of the report underneath? | 0.69 | 0.93 |
| For here, or take away? | For here or to go? | 0.74 | 0.97 |
| Your order will be ready in five minutes. | (exact) | 1.00 | 0.98 |
| I will bring it to your table. | I will bring him to your table. | 0.95 | 0.99 |
| Sorry, we are out of that today. | We're out of that today. | 0.85 | 0.97 |
| Your total is on the screen. | Your crush is on the screen. | 0.82 | 0.86 |
| Please tap or insert your card. | (exact) | 1.00 | 0.99 |
| Please show your receipt. | Please show your card. | 0.80 | 0.99 |

Mean similarity **0.879**, exact 3/10, mean confidence 0.908.

**Key finding: confidence does not track correctness.** A wrong translation
scored 0.93–0.99; an exact one scored 0.51. CounterBridge therefore never
presents confidence as a correctness score — the customer confirms the
text ("That's right / Not right — sign again"), and only very low
confidence (<0.70, which did correctly flag a garbled 1.2s clip at 0.24)
triggers a re-sign prompt.

## Round 2 — reworded weak phrases + context hints

| Change | Before | After |
|---|---|---|
| "What name is the order under?" → "What is your name for the order?" | 0.69 | **0.97** |
| "For here, or take away?" → "For here, or to go?" | 0.74 | **1.00 exact** |
| "Your total is on the screen." → "The price is on the screen." | 0.82 | **1.00 exact** |
| "Please show your receipt." → "Please show your paper receipt." | 0.80 | **0.84** (still read as "paper card" — known ambiguity, confirm-back covers it) |
| "Sorry, we are out of that today." → "…sold out today." | 0.85 | 0.75 — **rejected, kept original** |
| Context hint on weak clips | name 0.69→0.79 | helped 1 of 3; no effect on total/receipt |

Shipped quick phrases use the winning wording. Context hint chips
(coffee / pharmacy / payment / tickets) added to the customer panel.

## After (same 10 slots, shipped wording)

Mean similarity **0.943** (from 0.879), exact-or-near (≥0.95) 7/10
(from 4/10). Remaining known ambiguities: receipt→card, pronoun
it→him, dropped "Sorry" — all caught by the customer confirm-back step,
which is why it exists.
