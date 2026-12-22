# CineRank

CineRank is a full-stack movie discovery app. Search [TMDB](https://www.themoviedb.org/), rate films from 1 to 5 stars, and open **For You** to see up to ten movies you haven't rated. Each recommendation includes a reason, from a shared genre to popularity among other viewers.

The recommender combines **item–item collaborative filtering** and **TF-IDF** using **reciprocal rank fusion**. In a four-way MovieLens comparison, popularity had the highest recall, while item–item recommendations reached more of the catalog. [See the results and limitations](#movielens-results).

[Run locally](#run-locally) · [Try the demo](#try-the-demo) · [How ranking works](#how-ranking-works) · [REST API](#rest-api) · [Tests](#tests)

## Run locally

Use Python 3.13, PostgreSQL 16, and Node.js 24 with npm. The commands below assume a macOS or Linux shell. Start both terminals in the repository root.

### 1. Configure the backend

Start PostgreSQL. For a fresh local setup, create the database with `createdb movie_recommender` using a role that can create databases. Skip this if you already have a database.

```bash
cd backend
test -d venv || python3.13 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
```

Edit `backend/.env` using the [configuration guide](docs/CONFIGURATION.md):

- Set `SECRET_KEY` to a private Django signing key. To generate one, run `python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"`.
- Set `DB_USER` to your PostgreSQL role, replacing the template placeholder. Check `DB_PASSWORD`, `DB_NAME`, `DB_HOST` and `DB_PORT` against your local instance.
- Set `TMDB_API_KEY` to a [TMDB API key](https://developer.themoviedb.org/docs/getting-started) for search and movie details. The seeded recommendation list works without a key.

Keep `.env` out of Git. The frontend doesn't need the TMDB key.

### 2. Migrate and start Django

In the same terminal, run migrations even if you've used CineRank before. The `ratings` migration `0002_rating_genres` adds optional genre metadata. Existing ratings can still match by title.

```bash
python manage.py migrate
# Optional, for a fresh local demo database only:
# python manage.py shell -c "import seed_demo_data"
python manage.py runserver 127.0.0.1:8000
```

### 3. Start React

In the second terminal:

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). The UI calls `http://127.0.0.1:8000` by default. To change it, set `VITE_API_BASE_URL` in `frontend/.env` without a trailing slash and restart Vite.

## Try the demo

An empty database has no movies to recommend. If you skipped the optional seed command, run the [seed script](backend/seed_demo_data.py) in another terminal from the repository root. **Use a local demo database only.** The script creates missing users and updates sample ratings even for existing usernames. It doesn't reset passwords or remove other ratings.

```bash
cd backend
source venv/bin/activate
python manage.py shell -c "import seed_demo_data"
```

1. Sign in as `alice` with `demo1234`. Newly created `bob` and `carol` accounts use the same demo password.
2. Open **For You**. With only the seed data, Alice gets **Pulp Fiction**, **Parasite**, and **Forrest Gump**, in that order. The API reports `hybrid_rrf`.
3. With a TMDB key configured, open **Parasite**, rate it five stars, and return to **For You**. Only **Pulp Fiction** and **Forrest Gump** remain. **Profile** shows the new rating.

## Architecture

- **Frontend:** React 19, JavaScript, React Router and Vite. The [For You page](frontend/src/pages/RecommendationsPage.jsx) displays the ranking method and a reason for each result. Watchlists and recent searches live in browser storage, not in the account.
- **Backend:** Python, Django 6 and Django REST Framework. Django proxies search and details to TMDB. The [recommendation endpoint](backend/recommendations/views.py) converts database rows to plain rating events and calls the [ranking pipeline](backend/recommendations/recsys/pipeline.py) in the API process.
- **Storage:** PostgreSQL holds users, tokens and ratings. Each rating stores a TMDB movie ID plus optional title, genres and poster URL. This avoids maintaining a separate movie catalog, but **only movies rated by someone in the app can be recommended**.

Generating the recommendation list requires neither a TMDB call nor MovieLens files.

## How ranking works

Movies rated **4 or 5 stars** seed both candidate lists. Every movie the user has rated is excluded from the results, even if they gave it just one star.

1. **[Item–item cosine](backend/recommendations/recsys/item_item.py).** Build a sparse movie-by-user matrix with SciPy. Compute cosine similarities one row at a time to avoid storing a full movie-by-movie matrix. Keep up to 20 positive neighbors per movie, excluding itself. Each liked movie contributes `similarity × user rating` to its neighbors. The sum ranks candidates; it isn't a predicted star rating.
2. **[TF-IDF retrieval](backend/recommendations/recsys/content.py).** Vectorize each movie's title and genres with scikit-learn. Average the vectors of liked movies, then find movies with positive cosine similarity to that profile. This can find a match even when no one has rated both films.
3. **[Reciprocal rank fusion](backend/recommendations/recsys/hybrid.py).** Take up to 50 candidates from each list. Each appearance contributes `1 / (60 + rank)`, starting at rank 1. Add the contributions, break ties by ascending TMDB ID, and return up to 10 unique movies. Ranks let the two methods contribute without assuming their raw scores are comparable.

For example, a movie ranked second on both lists scores `2/62`, beating a movie ranked first on only one list (`1/61`).

The API reports `hybrid_rrf` when both lists contribute, or `item_item` or `content` when only one has matches. If neither has matches, including for new users, `fallback_popular` sorts unrated films by rating count, then average rating, then ascending ID. If no unrated films remain, `empty` returns an empty list and a message.

## MovieLens results

The [offline evaluation](backend/recommendations/recsys/cli.py) compares four strategies on **100,836 ratings** from [MovieLens Latest Small](https://grouplens.org/datasets/movielens/latest/). These are test-set results, not measurements of the running app.

| Strategy | Recall@10 | NDCG@10 | Catalog coverage@10 |
| --- | ---: | ---: | ---: |
| Popularity | **0.0474** | **0.1042** | 0.75% |
| Item–item cosine | 0.0338 | 0.0611 | **1.41%** |
| TF-IDF | 0.0000 | 0.0000 | 1.12% |
| Hybrid RRF | 0.0254 | 0.0339 | 1.30% |

**Popularity won on both ranking metrics.** Item–item surfaced the most distinct movies. TF-IDF had no relevant hits in the top ten, and adding it through fusion did not improve on item–item alone in this run.

Recall measures the fraction of relevant movies retrieved per user. NDCG gives more credit for relevant movies near the top. Both are averaged across users. Coverage is the fraction of the 7,867 training movies that appeared in at least one top-ten list.

### Evaluation protocol

- **Split:** Sort all ratings by timestamp, breaking ties by user and movie ID. The global 80/10/10 split yields 80,668 training, 10,083 validation and 10,085 test ratings. Only training ratings form model inputs and user histories. Already-rated training movies are excluded from recommendations.
- **Selection:** Choose the item neighbor count from 10, 20 and 40 using validation NDCG@10. The offline run selected 40; the app uses 20. The offline hybrid uses MovieLens titles and genres, not the PostgreSQL catalog or the app's popularity fallback.
- **Eligibility:** A relevant movie must be rated at least 4 in the evaluation split and appear in the training catalog. Of 74 test users, 54 had no training history and two others had no positive test rating. All four methods used the same **18 eligible users**. The catalog rule excluded 235 positive user–movie pairs, leaving 320. This small sample says little about new users.

### Reproduce the comparison

From the repository root, after installing the backend dependencies:

```bash
cd backend
source venv/bin/activate
python -m recommendations.recsys.cli --include-hybrid --output ../data/cinerank-eval.json
```

The CLI downloads MovieLens on first use and checks the archive against the [pinned SHA-256](backend/recommendations/recsys/movielens.py). Add `--skip-download` if `data/ml-latest-small/` already contains `ratings.csv` and `movies.csv`. No database or TMDB key is needed.

The table reports the four-strategy run from 2026-12-22. In the output JSON, `test` contains popularity and item–item, and `hybrid.test` contains TF-IDF and RRF. The [original two-strategy report](docs/experiments/movielens_small.json) contains only the first two rows. The command above leaves that file unchanged.

## REST API

Registration and login return a user and a Django REST Framework token. Send `Authorization: Token <token>` on protected requests. The React client stores the token in `localStorage`; a successful logout revokes it on the server.

| Method | Path | Token | Purpose |
| --- | --- | --- | --- |
| GET | `/api/movies/search?query=Inception` | No | Search TMDB by title |
| GET | `/api/movies/<movie_id>/` | No | Get TMDB movie details |
| POST | `/api/auth/register/` | No | Create an account |
| POST | `/api/auth/login/` | No | Sign in with `username` and `password` |
| GET | `/api/auth/me/` | Yes | Get the current profile and rating count |
| POST | `/api/auth/logout/` | Yes | Revoke the token |
| GET, POST | `/api/ratings/` | Yes | List your ratings or create/update one |
| GET, DELETE | `/api/ratings/<movie_id>/` | Yes | Read or remove your rating |
| GET | `/api/recommendations/` | Yes | Get the For You list |

Example `POST /api/ratings/` body:

```json
{
  "movie_id": 496243,
  "score": 5,
  "title": "Parasite",
  "genres": ["Comedy", "Thriller", "Drama"]
}
```

The database enforces one rating per user and TMDB ID. The API validates scores from 1 to 5, rejects `user` and `user_id` in the request body, and returns `201` for both creates and updates. Omitting `title`, `genres` or `poster_url` preserves existing values. If you haven't rated a movie, GET returns `{"rated": false}` and DELETE returns `404`. Deletion is API-only.

`GET /api/recommendations/` returns `method` and `results`. Each result includes `movie_id`, `title`, `poster_url` and `reason`. An empty list also includes a `message`.

## Tests

From `backend/` with the virtual environment active:

```bash
python manage.py test --settings=config.test_settings
python manage.py test --settings=config.test_settings_postgres
```

The first command uses in-memory SQLite. The second creates and drops `cinerank_isolated_test` on your configured PostgreSQL server. Reserve that name for testing and use a role with permission to create databases.

All 61 tests passed on both databases on 2026-12-22. They cover authentication, rating ownership, hybrid ordering, fallback behavior and evaluation metrics. To check the frontend production build, run `npm run build` from `frontend/` after `npm ci`.

## Deployment and limits

The full app runs locally. The [AWS Lambda adapter](backend/config/lambda_handler.py) uses Mangum to expose Django's ASGI application. The [packaging guide](docs/DEVELOPMENT.md) covers the TMDB proxy. Accounts, ratings and recommendations require PostgreSQL; the Lambda example does not provision it.

For You reads the full ratings table and fits both models on each personalized request. That keeps changes visible immediately, but the work grows with the catalog. There are no precomputed model files or cached recommendation lists.

## Data sources

This product uses the TMDB API but is not endorsed or certified by TMDB. MovieLens data is provided by [GroupLens Research](https://grouplens.org/datasets/movielens/); see the [dataset README](https://files.grouplens.org/datasets/movielens/ml-latest-small-README.html) for usage terms.
