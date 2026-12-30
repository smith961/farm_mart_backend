# Farm Mart Flask backend

## Run

Use Python 3.11. From this repository, create a virtual environment, install `requirements.txt`, and run `python server/app.py`. The development server listens on `127.0.0.1:4000` and creates missing tables on startup. The React frontend proxies its `/api` requests to that port.

The default database is `server/instance/farm-mart.sqlite`. To use an existing database, set `FARM_MART_DATABASE_URL` to its SQLAlchemy connection URL. The marketplace uses the existing `users` table and adds tables for farm profiles, listings, and sessions. Schema setup adds the password column if the older `users` table lacks it. Back up an existing database before running schema setup. For WSGI deployment, run `flask --app server/app.py init-db` before starting the application. Set `FARM_MART_SECRET_KEY` to a deployment secret and `FARM_MART_SECURE_COOKIES=true` for HTTPS. `HOST` and `PORT` apply when running `server/app.py` directly.

If this repository is inside the frontend folder and the React app has been built there, Flask also serves the frontend. The older Flask routes remain available for existing callers.

## Marketplace endpoints

| Route | Purpose |
| --- | --- |
| `POST /api/farmers` | Register and sign in a farmer |
| `GET /api/session` | Read the current session and farm profile |
| `POST /api/session` | Sign in with an existing account |
| `DELETE /api/session` | Sign out |
| `PUT /api/farmers/me` | Set up a farm profile for an existing user |
| `GET /api/farms/<id>` | Read the public farm name and available listings |
| `GET /api/listings` | Browse public listings with their chosen contact details. Accepts an optional `limit`. |
| `GET /api/listings/<id>` | Read one public listing, including photo URLs |
| `GET /api/listings/<id>/photos/<photo_id>` | Read a photo attached to a public listing |
| `GET /api/my-listings` | Read the signed-in farmer's listings |
| `POST /api/listings` | Publish a listing as a signed-in farmer |
| `PATCH /api/listings/<id>` | Edit a listing owned by the signed-in farmer |
| `DELETE /api/listings/<id>` | Remove a listing owned by the signed-in farmer |

The publish and edit endpoints accept JSON listing fields or multipart form fields with up to four `photos` files. Multipart edits use repeated `keepPhotoId` fields to retain existing photos. Each upload must be a JPEG, PNG, or WebP file of 5 MB or less.

Listings have a `kind` of `livestock` or `produce`. Livestock uses the `animal` selling unit. Produce supports `kg`, `crate`, `bunch`, `bag`, `basket`, `dozen`, or `item`. Schema setup preserves pre-existing listings with the livestock category and per-animal pricing.

Run the marketplace tests with `python -m unittest discover -s server -p test_marketplace.py`.

## Super admin

Run schema setup on the configured database before deploying the updated backend. It creates the super-admin membership table and keeps existing listings visible.

```shell
flask --app server/app.py init-db
flask --app server/app.py super-admin admin@example.com
```

Use the email of an existing account and sign in at `/admin` on the frontend. Super admins can review accounts and farms and hide or restore listings. A hidden listing's owner can still edit it.

To remove access, run `flask --app server/app.py super-admin --revoke admin@example.com`. In Render, run these commands with the service's `FARM_MART_DATABASE_URL` pointing to the intended database.
