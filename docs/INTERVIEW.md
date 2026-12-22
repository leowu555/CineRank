# CineRank study guide (private)

This file is for interview prep. It is **not** linked from the public README.

**Git status of this file:** it is **untracked** (`?? docs/INTERVIEW.md`). It is **not** listed by `git ls-files`, and `git check-ignore` does **not** ignore it. A later `git add docs/` or `git add .` **would** stage it. Do not assume `.gitignore` hides it.

Scope: stages 1–3 as implemented. Hybrid TF-IDF/RRF is appendix-only.

---

## A. Project overview

### 30 seconds

CineRank is a small full-stack movie app. You search live TMDB titles, log in, rate movies 1–5 in Postgres, and open For You. For You runs **item–item collaborative filtering**: movies that share raters with movies you liked. If that produces nothing, it lists **popular** unseen titles instead. Offline, the same two methods are compared on MovieLens; on the test split **popularity scored higher** than item–item (18 users).

### 90 seconds

The UI is React. The API is Django REST Framework with token auth. Search and details call TMDB; we do not store a movie catalog. Ratings store the TMDB id plus title/poster for display.

Collaborative filtering here means: people who rated movie A also rated movie B, so A and B are “similar.” We represent each movie as a vector of **users’ scores**, keep that matrix **sparse** (only real ratings), take cosine similarity, and recommend neighbors of titles you scored at least 4, excluding anything you already rated. Fitting those neighbors happens **inside the HTTP request**. There is no precomputed model file.

Separately, a CLI loads MovieLens (different ids, never written into Django), splits ratings by time, fits only on the past, and reports Recall@10 / NDCG@10 / coverage. Popularity beat item–item on test. That experiment is **not** a measurement of the live For You page (different data, different neighbor `k`).

### Deeper walkthrough

**Problem.** A search app without ratings is just TMDB. Personalized lists need a model that (1) never recommends what you already rated, (2) degrades honestly when data is thin, (3) can be explained and tested.

**Solution.** Application path: Postgres ratings → `pipeline.recommend` → item–item, else popularity, else empty. Evaluation path: same `ItemItemModel` and `rank_popularity` on MovieLens events.

**Evidence of what works (recorded, not assumed live):**

- 55 Django tests OK on SQLite and on isolated Postgres `cinerank_isolated_test` (2026-10-27).
- `npm run build` OK.
- Eval JSON written by `python -m recommendations.recsys.cli --skip-download`.
- Browser login→rate→For You against your development DB was **not** recorded (servers were down). Seed-based For You lists were computed from `seed_demo_data.py` + the current pipeline in Python, not from a screenshot.

---

## B. Architecture and end-to-end flows

### Search

1. `HomePage.jsx` `runSearch` → `GET {API_BASE_URL}/api/movies/search?query=…` (no auth). Default `API_BASE_URL` is `http://127.0.0.1:8000` (`frontend/src/api.js`).
2. `movies.views.search_movies` requires `query`; otherwise 400. Calls TMDB `/3/search/movie` with `TMDB_API_KEY` from the environment (`movies/views.py` also calls `load_dotenv()` on its own, separate from `config.environ`).
3. Response `{ results: [{ id, title, overview, poster_url, release_date, vote_average }] }`. `id` is TMDB.
4. Failures: TMDB non-200 → 500 `{error: "Failed to fetch data from TMDB"}`; network exception → 500 generic message. Client shows `data.error` or a CORS hint.

Sort on the home page is **client-side** on that list. It is not a recommendation.

### Details

`MovieDetailsPage.jsx` → `GET /api/movies/{movieId}` → `get_movie_details` → TMDB `/3/movie/{id}`. 404 from TMDB → 404. Adds `genres` as name strings.

### Register / login / session

- Register: `POST /api/auth/register/` `RegisterSerializer` (password min length 6) → `User.objects.create_user` → `Token` → `{ token, user }`. `AuthContext.register` writes `localStorage` keys `movie-recommender-token` and `movie-recommender-user`.
- Login: `POST /api/auth/login/` looks up username, `check_password`. Missing fields or bad password → **400** (not 401) `{error: "Invalid username or password."}`. Success: `get_or_create` token.
- `GET /api/auth/me/`: `IsAuthenticated` + `TokenAuthentication`. On 401, `AuthContext` clears localStorage.
- Logout: `POST /api/auth/logout/` deletes tokens for `request.user`. UI also clears localStorage.

**Authentication** = proving who you are (valid token). **Authorization** = only your rows (`filter(user=request.user)`). A stolen token is still that user; there is no per-object ACL beyond ownership.

### Create / update rating

`MovieDetailsPage.handleRate` → `POST /api/ratings/` with `{ movie_id, title, poster_url, score }` and the token.

`ratings.views.ratings_list_create`:

- 401 if no token.
- `RatingSerializer`: score must be 1–5; `user` / `user_id` in the body → 400.
- `update_or_create(user=request.user, movie_id=…)` so a second POST **overwrites** score. HTTP status is **201 even on update**.
- Unique `(user, movie_id)` is also in `Rating.Meta.unique_together` / migration.

### Delete rating

`DELETE /api/ratings/<movie_id>/` → 204 if that user has the row, 404 otherwise. **The React details page never calls DELETE.** Tests cover it (`ratings/tests.py`, `recommendations/tests.py`).

GET `/api/ratings/<id>/` returns `{ rated: false }` if missing, or the rating plus `rated: true`.

### Profile

`ProfilePage.jsx` → `GET /api/ratings/` → `{ results: [...] }` only for `request.user`. `GET /api/auth/me/` supplies `ratings_count` via `UserSerializer.get_ratings_count`.

### For You

1. `RecommendationsPage.jsx` redirects to `/login` if not authenticated.
2. `GET /api/recommendations/` with token. 401 without.
3. `recommend_movies` loads **every** `Rating` (`values(...)`), maps to `RatingEvent` (`item_id` = TMDB `movie_id`).
4. `pipeline.recommend(events, request.user.id)` default `cf='item_item'`.
5. JSON: `{ results, method }` and `message` only when empty. Each result: `movie_id`, `title`, `poster_url`, `reason`. No `predicted_score`.

If item–item returns a non-empty list, popularity is **not** mixed in. Popularity runs only when CF is empty.

### Failure behavior (short)

| Case | Result |
|------|--------|
| No token on ratings/recs | 401 |
| Bad TMDB key / TMDB down | 500 on search/details |
| Rate another user’s id in the body | 400 |
| Delete someone else’s rating | 404 |
| Rated entire local catalog | `method: empty` |

### Four separations (say these clearly)

1. **App users** = Django `auth.User` primary keys. **Benchmark users** = MovieLens `userId`. Never inserted into Django by the eval CLI.
2. **TMDB movie ids** on `Rating.movie_id`. **MovieLens `movieId`** in eval. `links.csv` mapping exists in `id_map.py` for experimental hybrid only; the live API does not translate ids.
3. **Live data** = PostgreSQL. **Benchmark data** = CSV under `data/ml-latest-small/` (gitignored). Eval does not `Rating.objects.create`.
4. **Fit** = build neighbor lists (`ItemItemModel.fit`) or popularity counts. **Score** = `recommend` / `rank_popularity` for one user. Eval: fit train once, score many users. App: `rank_item_item` fits **and** scores on every GET.

**Experimental vs verified:** hybrid modules are not imported by `views.py`. Lambda is a Mangum wrapper plus a zip recipe; **no live Function URL check** in the verification pass. Personalized recs are not designed to run on Lambda without Postgres.

---

## C. Main files and functions

Skip lockfile soup, migrations boilerplate, Vite template README, empty `watchlist` models.

### Django core

| File | Why it exists | Important symbols | Called by / calls | Flow | Design / limit |
|------|---------------|-------------------|-------------------|------|----------------|
| `backend/config/settings.py` | Project settings | `DATABASES` Postgres, `REST_FRAMEWORK` TokenAuthentication, `INSTALLED_APPS` | `manage.py`, Lambda, tests | Whole API | Default DB is your machine’s Postgres, not SQLite |
| `backend/config/environ.py` | Secrets and flags from env | `require_secret_key`, `parse_debug`, `parse_allowed_hosts`, `load_local_env` (`override=False`) | `settings.py` | Startup | Missing `SECRET_KEY` crashes the process |
| `backend/config/urls.py` | Routes `/api/movies/`, `/auth/`, `/ratings/`, `/recommendations/` | `urlpatterns` | Django | All HTTP | Watchlist app is **not** included |
| `backend/config/asgi.py` | ASGI entry | `application` | `lambda_handler`, uvicorn | | |
| `backend/config/lambda_handler.py` | Mangum adapter | `handler = Mangum(application, lifespan="off")` | AWS if packaged | Search/details **if** DB/env allow | **Packaging**, not a verified deploy. `lifespan="off"` avoids Mangum lifespan bugs |
| `backend/LAMBDA_HANDLER.txt` | Documents handler string | `config.lambda_handler.handler` | Humans / deploy scripts | | |
| `backend/config/test_settings.py` | In-memory SQLite tests | overrides `DATABASES` | `manage.py test` | CI-style local | Does not touch `movie_recommender` |
| `backend/config/test_settings_postgres.py` | Isolated Postgres tests | `TEST.NAME = cinerank_isolated_test` | optional test run | | Creates/drops that DB; not `movie_recommender` |
| `backend/config/tests.py` | Env parsing tests | `RequireSecretKeyTests`, `ParseDebugTests` | test runner | | `SimpleTestCase` (no DB) |

### Accounts and ratings

| File | Why | Symbols | Neighbors | Flow | Note |
|------|-----|---------|-----------|------|------|
| `backend/accounts/views.py` | Auth HTTP | `register`, `login`, `logout`, `me` | serializers, `Token` | Login | Bad password is 400 |
| `backend/accounts/urls.py` | `/register/` etc. | | | | |
| `backend/accounts/serializers.py` | Validation | `RegisterSerializer`, `UserSerializer`, `RatingSerializer` | `ratings.views` | Ratings | Ownership cannot be set from JSON |
| `backend/accounts/tests.py` | Auth API tests | `AuthAPITests` | | | |
| `backend/ratings/models.py` | Persistence | `Rating` | views, recs view | Rate | `unique_together`; score has **no** DB 1–5 check |
| `backend/ratings/views.py` | List/create/detail | `ratings_list_create`, `rating_detail` | `RatingSerializer` | Rate | POST always 201 |
| `backend/ratings/urls.py` | `''` and `<movie_id>/` | | | | |
| `backend/ratings/tests.py` | Ownership, scores | `RatingAPITests` | | | |
| `backend/ratings/migrations/0001_initial.py` | Schema | | | | Matches `unique_together` |
| `backend/movies/views.py` | TMDB proxy | `search_movies`, `get_movie_details` | `requests` | Search | Extra `load_dotenv()` |
| `backend/movies/urls.py` | Dual slash/no-slash routes | | | | Avoids Function URL 301 issues historically |
| `backend/movies/tests.py` | Mocked TMDB | `MoviesAPITests` | | | No live TMDB |

### Recommendations (Django + recsys)

| File | Why | Symbols | Neighbors | Flow | Note |
|------|-----|---------|-----------|------|------|
| `backend/recommendations/views.py` | HTTP adapter | `_rating_events`, `recommend_movies` | `pipeline.recommend` | For You | Loads **all** rows every GET |
| `backend/recommendations/urls.py` | `''` → recommend | | | | |
| `backend/recommendations/recsys/config.py` | Shared constants | `APP_NEIGHBOR_K=20`, `EVAL_LIST_K=10`, `EVAL_NEIGHBOR_K_GRID=(10,20,40)` | item_item, evaluate | App vs eval k | Eval k is **not** copied into the view |
| `backend/recommendations/recsys/types.py` | Records | `RatingEvent`, `Recommendation`, `RecommendResult`, `POSITIVE_RATING_THRESHOLD=4` | everywhere in recsys | | |
| `backend/recommendations/recsys/meta.py` | Helpers | `item_meta`, `rated_item_ids`, `catalog_item_ids` | popularity, item_item | Display | Last title/poster wins |
| `backend/recommendations/recsys/popularity.py` | Baseline + fallback | `popularity_stats`, `rank_popularity` | pipeline, evaluate | Fallback / eval | Count, mean, id |
| `backend/recommendations/recsys/item_item.py` | Live CF | `ItemItemModel.fit/recommend`, `rank_item_item` | pipeline, evaluate | For You + eval | CSR items×users; k neighbors |
| `backend/recommendations/recsys/user_cf.py` | **Replaced** path | `rank_user_user` | `pipeline.recommend(..., cf='user_user')` only | Not used by views | Dense zeros |
| `backend/recommendations/recsys/pipeline.py` | Orchestration | `recommend` | views, tests | For You | empty → CF → popularity → empty |
| `backend/recommendations/recsys/movielens.py` | Download/load CSVs | `download_ml_small`, `load_ratings_csv`, checksum | CLI | Eval | SHA-256 pin |
| `backend/recommendations/recsys/splits.py` | Time split + eligibility | `chronological_split`, `history_and_relevant` | evaluate | Eval | Train history only |
| `backend/recommendations/recsys/metrics.py` | Recall, NDCG, coverage | `recall_at_k`, `ndcg_at_k`, `catalog_coverage` | evaluate | Eval | Undefined if no relevant |
| `backend/recommendations/recsys/evaluate.py` | Strategy runners + tune | `evaluate_popularity`, `evaluate_item_item`, `tune_neighbor_k` | CLI | Eval | `fit(train)` only |
| `backend/recommendations/recsys/cli.py` | CLI | `main` | prints JSON | Eval | Default **no** hybrid |
| `backend/recommendations/tests.py` | API recs | `RecommendationAPITests` | | | create/update/delete vs recs |
| `backend/recommendations/tests_recsys.py` | Unit ranking | `ItemItemTests`, `PipelineTests` | | | No DB |
| `backend/recommendations/tests_eval.py` | Metrics/splits (+ hybrid units) | `MetricTests`, `SplitTests`, `ContentHybridTests` | | | Hybrid **units** only |
| `backend/seed_demo_data.py` | Demo users | `USER_RATINGS` | optional shell | Demo | Not eval data |

**Experimental (not live API):** `content.py` (`ContentModel`), `hybrid.py` (`reciprocal_rank_fusion`), `hybrid_eval.py`, `id_map.py`. Wired only via `cli --include-hybrid`.

### Frontend

| File | Why | Symbols | Flow | Note |
|------|-----|---------|------|------|
| `frontend/src/main.jsx` | Mount | | | |
| `frontend/src/App.jsx` | Routes | paths above | | |
| `frontend/src/api.js` | Base URL + `authHeaders` | | All fetches | Token prefix `Token ` |
| `frontend/src/context/AuthContext.jsx` | Session | `login/register/logout`, `TOKEN_KEY` | Auth | Token in localStorage |
| `frontend/src/pages/HomePage.jsx` | Search | `runSearch` | Search | |
| `frontend/src/pages/MovieDetailsPage.jsx` | Details + stars | `handleRate` | Rate | No delete |
| `frontend/src/pages/RecommendationsPage.jsx` | For You | `method` badge | Recs | |
| `frontend/src/pages/ProfilePage.jsx` | History | | | |
| `frontend/src/pages/WatchlistPage.jsx` | Device list | | | Copy still says Postgres watchlist is future; **accounts already exist** (copy drift) |
| `frontend/src/utils/storage.js` | `WATCHLIST_KEY`, `RECENT_KEY` | | Watchlist | Not per user |
| `frontend/src/components/Layout.jsx` | Nav | | | Watchlist badge from localStorage |

### Manifests and artifacts

- `backend/requirements.in` / `requirements.txt` — direct vs locked Python deps (sklearn, scipy, Django, …).
- `frontend/package.json` / `package-lock.json` — React, Vite; `@types/react` is types-for-editor, **not** a TypeScript app.
- `docs/experiments/movielens_small.json` — recorded eval (`hybrid: null`).
- `backend/.env.example` — variable names only. Never commit real `.env`.

---

## D. Algorithms, step by step

Terms: **collaborative filtering (CF)** = recommend from other people’s ratings. **Item–item** = similar **movies**. **Cosine similarity** of two vectors `a,b` is `(a·b) / (‖a‖ ‖b‖)` (angle; 1 = same direction). **CSR** = compressed sparse row: store only nonzero entries.

### D.1 Live item–item (`ItemItemModel`)

**Matrix.** Rows = movies (`item_ids` sorted), columns = users (`user_ids` sorted). Entry `(i,u)` = score if observed. Shape `I × U`. Built in `fit`.

**CSR.** `csr_matrix((data, (rows, cols)), shape=(I, U))`. Missing pairs are not stored.

**“Sparse ≠ unknown as a third value.”** Cosine still treats a missing cell as 0 in the dot product. What sparsity **does**: no dense `I×U` or `I×I` array. What it **does not**: magically ignore missing dimensions. If nobody in common rated both movies, `a·b = 0`, similarity 0, not stored as a neighbor (`sim > 0` required).

**Positive threshold.** Scoring uses `r(u,i) ≥ 4` (`POSITIVE_RATING_THRESHOLD`). **Fit uses all observed scores**, including 0.5–3.5 on MovieLens and 1–3 on the app.

**Cosine, self, top-k.** For each item `i`:

```text
sims = cosine_similarity(row_i, all_rows)   # length I, dense
sims[i] = -1                                 # never a self-neighbor
take indices of the largest min(k, I-1) values (argpartition + sort)
keep those with sims[j] > 0
```

`k` is `APP_NEIGHBOR_K` (20) on the API. You may store **fewer than 20** if many similarities are ≤ 0.

**Aggregation.**

```text
score(j) = 0
for each rating (i, r) of user u with r ≥ 4:
    for each neighbor (j, sim) of i:
        if j not in user's rated set:
            score(j) += sim * r
sort by score descending, then j ascending
take `limit` (10)
```

**Exclusions.** Anything in `exclude_item_ids` (API: all movies that user rated, any score). Eval: movies in **train** history.

**Short lists.** If few neighbors fire, the list is shorter than 10. The API does **not** pad with popularity in that case—popularity runs only when the CF list is **empty**.

**Fallback.** `pipeline.recommend`: if CF list empty and unseen catalog remains → `rank_popularity`. If user rated every catalog id → `empty`.

**Worked example (matches the formulas, tiny numbers).**

Three users, movies A,B.  
User 1: A=5, B=5. User 2: A=5, B=4. User 3: A=5.

Item vectors over users (1,2,3):  
A = (5, 5, 5), B = (5, 4, 0).

```text
A·B = 25+20+0 = 45
‖A‖ = √75 ≈ 8.660
‖B‖ = √41 ≈ 6.403
cos(A,B) ≈ 45 / 55.45 ≈ 0.811
```

User 3 history {A}. Neighbor B of A. `score(B) = 0.811 × 5`. B is recommended; A excluded.

On seed data (three demo users), Python on the current pipeline listed for `alice`: Pulp Fiction, Parasite, Forrest Gump (`method=item_item`). That is **not** a browser recording.

### D.2 Cost (verify against the loop)

Let `N` = number of rating rows, `I` = distinct items, `U` = distinct users, `k` = neighbor cap, `H` = user’s ratings ≥ 4.

- **Request I/O (app):** load `N` rows in `recommend_movies` — `O(N)` time and memory every GET.
- **Fit:** `for i in range(I): cosine_similarity(one row, whole matrix)`. One dense length-`I` vector per item, discarded after keeping `k` neighbors. **Peak extra memory O(I), not O(I²).** Runtime is still **one pass per item against all items** (about `O(I²)` similarity work in the worst case; sparse vectors make each cosine cheaper than a dense `U`-multiply). Recorded MovieLens train fit ~4 seconds (`fit_seconds` in JSON).
- **Score:** `O(H × k)`.
- Sparse storage of the **ratings** matrix is `O(N)`, not `O(I×U)`.

Do not claim “sparse cosine is O(k)” for **fit**. Fit is the expensive part.

### D.3 Popularity (`rank_popularity`)

Every rating in the list passed in (app: all Postgres ratings; eval: **train** only) increments that movie’s **count** and **sum**. Mean = sum/count.

Sort unseen movies by:

1. count descending  
2. mean descending  
3. `item_id` ascending  

`Recommendation.score` here is the **count**, not the mean. Reason string includes both.

Low scores **do** count toward popularity (a pile of 1s still increases count). Item–item scoring ignores history below 4, but those rows still affect **fit** cosine and **popularity**.

### D.4 Historical user–user (replaced)

`rank_user_user` builds a **dense** `U × I` NumPy array, **zeros for missing**, `cosine_similarity` between **users**, top 5 neighbors, recommend their ratings ≥ 4 you do not have, weight `sim × neighbor_score`.

Zeros make “never seen” look like a 0-star, which pulls users together for the wrong reason as the catalog grows. The **API does not call this**. `pipeline.recommend` only uses it if `cf='user_user'`. Views never pass that. Tests still cover it as a unit.

### D.5 Experimental appendix: TF-IDF / RRF

**Code:** `content.py` (`TfidfVectorizer` on MovieLens `title` + `genres` with `|` → space; user profile = mean TF-IDF of items rated ≥ 4; rank by cosine); `hybrid.py` RRF `1/(60+rank)` over top-50 lists, tie-break item id; `hybrid_eval.py`; CLI `--include-hybrid`.

**Wiring:** `views.py` does **not** import these. Default CLI leaves `"hybrid": null`.

**Tests:** `ContentHybridTests` (toy TF-IDF order, RRF arithmetic, missing TMDB links). That is **not** the MovieLens four-strategy table in the default JSON.

**A previous non-default CLI run** computed hybrid numbers, then the default CLI was re-run **without** `--include-hybrid`, overwriting the JSON. Do **not** quote hybrid MovieLens metrics unless you re-run with the flag and save a new file. Do **not** say the live app is hybrid.

---

## E. Evaluation and results

### Split

`chronological_split`: sort all MovieLens ratings by `(timestamp, user_id, item_id)`. First 80% **train**, next 10% **validation**, last 10% **test**. Global cutoffs, not per-user leave-one-out.

Timestamps in JSON: train end `1458635162`, val end `1498029421`, test end `1537799250` (Unix seconds).

### Fit / tune / test

- Popularity stats and item neighbors: **train ratings only**.
- `tune_neighbor_k`: evaluate item–item on **validation** for k in `{10,20,40}`; pick max NDCG@10 (if tie, the key uses `-k` so **smaller k** would win a pure tie; here 40 won clearly).
- **Test:** one eval with k=40, still `fit(train)`, **not** refit on train+val.

### Are validation ratings in test-time history?

**No.** `evaluate_item_item` / `evaluate_popularity` call `history_and_relevant(train, test, …)` and pass `history[user_id]` (train rows) into `model.recommend`. Validation interactions are **not** in that history and **not** in `fit` for the test numbers.

Consequence: a movie the user only rated in validation can still appear as a test candidate (not in the train exclude set). The protocol is leak-safe for **future test ratings** relative to train, and strict about not using val as extra history.

### Metrics (hand-checkable)

**Recall@10** = `|top10 ∩ relevant| / |relevant|`. Example: recommended `[1,2,3]`, relevant `{2,4}`, k=2 → `{2}` hit, recall `1/2`. If relevant is empty, the function returns `None` (user would have been excluded already).

**NDCG@10.** Gain 1 if the item is relevant, discounted by `1/log2(rank+1)` (rank 1-based). Divide by ideal DCG of putting all relevant items first (up to 10). Same example, k=2: DCG = `0 + 1/log2(3)`, IDCG = `1/log2(2)+1/log2(3)`, NDCG = that ratio (`tests_eval.py`).

**Coverage@10** = `|union of each eligible user’s recommended[:10]| / |train catalog|`. One global number, not averaged per user. Short lists contribute fewer ids.

**Users without eligible relevant items** are **dropped before** averaging (not scored as recall 0). That is why N=18 not 74.

### Cohort (verified against `history_and_relevant` + JSON)

| | Count |
|--|------:|
| Users with ≥1 test rating | 74 |
| No train history | 54 |
| Train history, no test rating ≥ 4 | 2 |
| All ≥4 test movies outside train catalog | 0 |
| Eligible | 18 |

**235 `dropped_relevant_not_in_catalog`:** for each user who **has train history and at least one ≥4 test movie**, add `|relevant_movie_ids − train_catalog|`. It is the number of **(user, movieId) pairs**, using a **set per user** (not raw rating rows). Independent check: 235 pairs, **193 distinct movies**, **15 of the 18 eligible users** had at least one such drop. The 54 cold test users are **not** included in 235. `relevant_items`: 320 is the sum of **in-catalog** relevant set sizes over the 18.

### Same eligibility, different lists

Both methods: train catalog only, exclude train history, same 18 users, same relevant sets, mean Recall/NDCG over those 18.

Popularity: rank **all** unseen train movies by count/mean/id, take 10.
Item–item: only movies that appear as **positive-similarity neighbors** of the user’s ≥4 train items. Lists can be shorter. That is why coverage can be **higher** for item–item (more diverse titles across users) while Recall/NDCG are **lower** (less overlap with each user’s test likes). **Coverage is not quality.**

### Actual test numbers

Popularity Recall@10 ≈ 0.047, NDCG@10 ≈ 0.104, coverage ≈ 0.007.  
Item–item k=40 Recall@10 ≈ 0.034, NDCG@10 ≈ 0.061, coverage ≈ 0.014.

Validation: item–item k=40 was best (Recall@10 ≈ 0.068 vs popularity ≈ 0.036). **Do not say item–item won overall.** Test did not replicate validation.

**k=20 vs k=40:** live For You uses 20 on TMDB/Postgres. Benchmark used 40 on MovieLens. Offline metrics ≠ live quality.
Small **N=18** plus a time split that drops 54 users: say this before any percentage.

---

## F. Engineering decisions and testing

**Why Django/DRF.** One app already had search, auth, ratings. Recs stay a Python package (`recsys`) with no Django imports so the CLI can import `ItemItemModel` without `runserver`.

**Why React.** Existing UI; JavaScript, not TypeScript (`@types/*` are editor-only).

**Why PostgreSQL.** Persistent users and ratings; `unique_together`. Tests also run SQLite to avoid touching that data, and isolated Postgres to catch engine differences.

**Why sklearn/SciPy.** CSR + `cosine_similarity` — standard, interview-explainable. Not PyTorch.

**Why tokens.** DRF `TokenAuthentication` matches `Authorization: Token`. JWT was removed from the lock; do not say JWT.

**Auth vs authz.** Token proves identity. Querysets filter `request.user`. Serializer rejects spoofed `user_id`. Unique pair is **DB**. Score 1–5 is **serializer only** — a bug/limit if someone uses the ORM directly.

**localStorage.** Fast watchlist without a table. Not synced across devices; not tied to the account. Auth token in localStorage is XSS-sensitive; fine for a local demo, not “production security.”

**SQLite tests** (`config.test_settings`): 55 tests, in-memory, no Postgres. Proves Python/DRF logic, recs math, authz.

**Postgres tests** (`config.test_settings_postgres`): same 55, database `cinerank_isolated_test` created and destroyed. Proves SQL uniqueness and queries on the real engine. **Did not** write `movie_recommender`.

**Tests do not prove:** live TMDB, live Lambda, browser UX, MovieLens quality on the app, performance SLOs, that item–item beats popularity.

**Frontend build** proves the production bundle compiles. It does not prove the demo flow.

---

## G. Interview preparation

### Claims

| I can support | I cannot support |
|---------------|------------------|
| Django + React + Postgres app, TMDB search/details | TypeScript app |
| Token auth, rating ownership tests | JWT |
| Sparse item–item cosine on CSR, k=20 in the API | PyTorch, LightGBM, two-tower |
| Popularity fallback with count/mean/id | Redis cache, precomputed serving |
| MovieLens chrono eval, Recall/NDCG/coverage, popularity **ahead** on test (18 users) | “Our model improved NDCG in production” |
| 55 tests SQLite + isolated Postgres; `npm run build` | Browser E2E in the last pass |
| Mangum handler + zip recipe | Live AWS deploy; Lambda serves For You |
| Hybrid **code** + unit tests + optional CLI flag | Hybrid in the API or default benchmark |

Unsupported unless you add them later: Redis, Docker, TypeScript, PyTorch, LightGBM, productionized, precomputed artifacts.

### Questions and answers (tie to files)

1. **What does the system do?** Search TMDB, rate in Postgres, For You via item–item (`pipeline.py`, `item_item.py`).  
   *Follow-up:* Where is the movie table? There isn’t one; TMDB ids on `Rating`.

2. **How does a search request travel?** `HomePage` → `search_movies` → TMDB → simplified JSON.  
   *Follow-up:* Auth? None. Failure? 400 empty query, 500 TMDB errors.

3. **Auth vs authz?** Token vs `filter(user=request.user)` + serializer ban on `user_id` (`ratings/views.py`, `RatingSerializer.validate`).

4. **Can I POST another user’s id?** 400; row still wouldn’t bind (`update_or_create(..., user=request.user)`).

5. **Why unique_together and serializer score?** Uniqueness in SQL; 1–5 only in Python. ORM could write score 0.

6. **Explain item–item.** Section D.1; `ItemItemModel.fit` / `recommend`.  
   *Follow-up:* Does sparse mean missing ≠ 0 in cosine? No; still a structural 0. Sparse is storage.

7. **Why not user–user?** Dense zeros; `user_cf.py` replaced for serving.

8. **What is the ranking formula?** `Σ sim(i,j) r(u,i)` for i rated ≥ 4. Not a predicted star.

9. **Popularity sort?** Count desc, mean desc, item_id asc. All train (eval) / all DB (app) ratings.

10. **When fallback?** CF list empty, unseen remain. Not used to pad a short CF list. (`pipeline.recommend`)

11. **Per-request cost?** O(N) load + fit over all items. `recommend_movies` + `rank_item_item`. Not precomputed.

12. **Eval protocol?** Time split, fit train, tune k on val NDCG, test once, train-only history. `evaluate.py`, `splits.py`.  
    *Follow-up:* Val in test history? No.

13. **Why did popularity win?** 18 users, 54 cold-start excluded; item–item neighbor lists ≠ full catalog; validation did not match test. JSON numbers.

14. **What is Coverage@10?** Union of lists / |catalog|. Higher for item–item here ≠ better ranking.

15. **Explain 74 / 54 / 2 / 0 / 18 and 235.** Section E; 235 is user–movie pairs among 15 eligible users, 193 distinct movies.

16. **k=20 vs 40?** `config.py`. Different datasets. Don’t quote 0.104 NDCG as For You.

17. **SQL for “my ratings”?** `Rating.objects.filter(user=request.user)` — parameterized ORM, not string-concat SQL.

18. **XSS/token?** Token in localStorage; XSS could steal it. Local demo.

19. **What do tests miss?** Live TMDB, browser, Lambda uptime, load.

20. **Would you ship this?** No: per-request fit, watchlist local, no delete UI, N=18, popularity won offline.

### Challenges (only real ones)

- **Self-recommendations.** Old fallback returned the user’s own top titles (`fallback_self`). Replaced with unseen popularity or `empty`. Tests fail if a rated id appears.
- **Dense user–user zeros.** Missing treated as 0-star; switched serving to item–item CSR.
- **Chrono split cold-start.** Most test users have no train history; metrics on 18 people; popularity won. Reported rather than hidden.
- **k mismatch.** Documented in `config.py` instead of silently copying MovieLens k=40 into the API.
- **Not invented:** outages, user growth, latency wins, production incidents.

### Hypothetical improvements (discussion only — **not built**)

Persist `ItemItemModel.neighbors` and refresh on a schedule; unify k; user-level time splits or a larger eligible cohort; rating delete in the UI; DB check constraint on score; persistent watchlist. Do not present these as done.

---

## H. Study and demo checklist

**Day order**

1. Architecture: this section B + `config/urls.py` + `App.jsx`.  
2. Flows: `AuthContext`, `ratings/views.py`, `movies/views.py`.  
3. Algorithms: `item_item.py`, `popularity.py`, `pipeline.py` (skip `user_cf.py` until you can contrast).  
4. Evaluation: `splits.py`, `evaluate.py`, `metrics.py`, `docs/experiments/movielens_small.json`.  
5. Tests/limits: `recommendations/tests.py`, `config/test_settings*.py`, README limitations.

**Demo script**

1. `runserver` + `npm run dev -- --host 127.0.0.1 --port 5173`.  
2. http://127.0.0.1:5173 — search Inception.  
3. Log in `alice` / `demo1234` (after seed).  
4. For You — expect unseen titles, badge `item item`.  
5. Open a recommended title, change stars, return to For You (create/update). Say delete is API-only.  
6. If asked about quality: open the JSON, popularity > item–item on test, N=18.

**If TMDB or servers are down**

- Draw the sequence on a whiteboard.  
- Run `DJANGO_SETTINGS_MODULE=config.test_settings python manage.py test` (no TMDB).  
- Walk `item_item.py` with the three-user cosine example.  
- Quote eval JSON. Do not fake a live search.

**If they ask hybrid / Redis / Docker / AWS at scale**

“Not in the served app. Hybrid is an optional CLI. Lambda is a Mangum wrapper, not a verified For You host.”
