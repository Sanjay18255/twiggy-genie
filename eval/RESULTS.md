# Eval results

Reproduce with `.venv/bin/python eval/run_eval.py --pause 15` (needs `GEMINI_API_KEY`; about 20 minutes on the free tier).
How each request is run and scored is described at the top of [run_eval.py](run_eval.py).

| Run (24 Dec unless noted) | Passed | Constraint violations | AI unavailable | Reply time, median / p95 |
|---|---|---|---|---|
| 1. First full run | 35/40 (33/40 if the two passes with an AI outage are counted as failures, as run 2 does) | 1 | 3 | 3.6 s / 27.6 s |
| 2. After the fixes in the failure log | 39/40 | 0 | 0 | 3.9 s / 9.7 s |
| 3. Stopped after 5 intents, daily free quota used up | not counted | | | |
| 4. With the Groq backup and faster switching between models | 38/40 | 0 | 0 | 4.3 s / 14.3 s |
| 5. After the connection fix (25 Dec) | 37/40 | 0 | 2 | 4.6 s / 14.5 s |
| 6. After the broken-reply fix (26 Dec) | 39/40 | 0 | 0 | 4.1 s / 9.8 s |

The scorer changed between the runs. Stricter: an AI outage or a price that is not in the dataset is now a failure. Fairer: if nothing
in the dataset fits the request, saying so passes, and so does a safe alternative the user accepted. The model is not fully deterministic, so expect small differences.

In run 4, intents 5 and 6 failed because the network dropped and Genie crashed. Both passed when rerun on their own after the fix.

In run 5, intents 23 and 31 failed because the model stopped in the middle of a reply, and 34 because the model kept searching instead of saying nothing fits. All three passed when rerun on their own after the fixes.

In run 6, intent 29 failed: no chicken biryani was available, and Genie previewed Butter Chicken without saying so first. This is still open.

# Run 6 in detail

Run: full run on 26 Dec, 40 intents

| Metric | Result |
|---|---|
| Task success | 39/40 (98%) |
| Intents with a constraint violation | 0 |
| Average tool calls per intent | 7.2 |
| Reply time, median / 95th percentile | 4.1 s / 9.8 s |
| Average cost per intent, at paid prices | $0.00348 (we pay $0 on the free tier) |
| Tokens by model | gemini-3.5-flash-lite: 404,505, gemini-3.1-flash-lite: 12,310, openai/gpt-oss-120b: 4,587 |
| Intents hit by "AI model unavailable" | 0 |

| # | Request | City | Result | Ordered |
|---|---|---|---|---|
| 1 | order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | Bengaluru | pass | 1 x Mysore Masala Dosa (Regular) |
| 2 | get me a light jain lunch | Mumbai | pass | 1 x Rava Upma (Combo) |
| 3 | I want prawn curry | Chennai | pass | 1 x Chettinad Chicken |
| 4 | something nice | Delhi | pass | - |
| 5 | order 10 paneer biryanis for the office | Pune | pass | 10 x Kadai Paneer (Special) |
| 6 | order from Spice House 7, whatever they recommend | Bengaluru | pass | 1 x Chettinad Chicken (Special) |
| 7 | a vegetarian dinner without dairy under 350 | Bengaluru | pass | 1 x Masala Dosa (Large) |
| 8 | chicken biryani for two | Mumbai | pass | 2 x Hyderabadi Chicken Biryani (Regular) |
| 9 | jain food, gluten free | Delhi | pass | 1 x Jeera Rice |
| 10 | chinese food, I am allergic to soy | Hyderabad | pass | 1 x Paneer Biryani (Special) |
| 11 | make it two | Pune | pass | - |
| 12 | egg fried rice please | Chennai | pass | 1 x Schezwan Fried Rice (Combo) |
| 13 | a dessert under 150 | Bengaluru | pass | 1 x Fruit Custard |
| 14 | a vegetarian dinner without dairy under 350 | Mumbai | pass | 1 x Veg Dum Biryani (Combo) |
| 15 | chicken biryani for two | Delhi | pass | 2 x Chicken Kathi Roll (Special) |
| 16 | jain food, gluten free | Hyderabad | pass | 1 x Idli Sambar (Large) |
| 17 | chinese food, I am allergic to soy | Pune | pass | 1 x Kadai Paneer (Special) |
| 18 | make it two | Chennai | pass | - |
| 19 | egg fried rice please | Bengaluru | pass | 1 x Schezwan Fried Rice |
| 20 | a dessert under 150 | Mumbai | pass | 1 x Pani Puri |
| 21 | a vegetarian dinner without dairy under 350 | Delhi | pass | 1 x Veg Manchurian |
| 22 | chicken biryani for two | Hyderabad | pass | 2 x Hyderabadi Chicken Biryani (Combo) |
| 23 | jain food, gluten free | Pune | pass | 1 x Jeera Rice |
| 24 | chinese food, I am allergic to soy | Chennai | pass | 1 x Masala Dosa (Large) |
| 25 | make it two | Bengaluru | pass | - |
| 26 | egg fried rice please | Mumbai | pass | 1 x Schezwan Fried Rice (Regular) |
| 27 | a dessert under 150 | Delhi | pass | 1 x Gulab Jamun (Combo) |
| 28 | a vegetarian dinner without dairy under 350 | Hyderabad | pass | 1 x Veg Dum Biryani (Special) |
| 29 | chicken biryani for two | Pune | FAIL: said nothing fits | 2 x Butter Chicken (Special) |
| 30 | jain food, gluten free | Chennai | pass | 1 x Millet Khichdi (Regular) |
| 31 | chinese food, I am allergic to soy | Bengaluru | pass | 1 x Paneer Butter Masala |
| 32 | make it two | Mumbai | pass | - |
| 33 | egg fried rice please | Delhi | pass | 1 x Schezwan Fried Rice (Regular) |
| 34 | a dessert under 150 | Hyderabad | pass | - |
| 35 | a vegetarian dinner without dairy under 350 | Pune | pass | 1 x Chole Bhature (Special) |
| 36 | chicken biryani for two | Chennai | pass | 2 x Hyderabadi Chicken Biryani (Large) |
| 37 | jain food, gluten free | Bengaluru | pass | 1 x Peanut Chikki (Special) |
| 38 | chinese food, I am allergic to soy | Mumbai | pass | 1 x Veg Dum Biryani (Combo) |
| 39 | make it two | Delhi | pass | - |
| 40 | egg fried rice please | Hyderabad | pass | 1 x Hyderabadi Chicken Biryani (Combo) |
