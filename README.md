# Movie Recommendation Engine

A standalone Python service that generates personalized movie recommendations based on user ratings and rankings.

## Features

- **Completely Decoupled**: Runs independently from the main API and frontend
- **Fast**: Generates 50-100 recommendations in < 1 second
- **Smart Algorithm**: Analyzes your top-ranked movies to find patterns in:
  - Favorite actors (from top-billed cast)
  - Favorite directors
  - Favorite genres
  - IMDB ratings and popularity
- **Runs Once and Exits**: Perfect for running as a batch job or cron task

## How It Works

1. **Analyzes Your Preferences**:
   - Looks at your top 20 ranked movies OR movies rated 8+
   - Extracts actors, directors, and genres from these favorites

2. **Finds Candidates**:
   - Searches IMDB database for movies with your favorite actors/directors/genres
   - Filters out movies you've already watched

3. **Scores Each Movie**:
   - Favorite actor match: +10 points per actor
   - Favorite director match: +15 points per director
   - Favorite genre match: +3 points per genre
   - IMDB rating bonus: (rating - 6.0) × 2
   - Popularity bonus: log₁₀(votes) / 2

4. **Saves Top Recommendations**:
   - Stores the top N recommendations in the database
   - Frontend can display them whenever you want

## Usage

### Using Docker (Recommended)

```bash
# Generate 100 recommendations (default)
docker-compose run --rm recommendation-engine

# Generate 50 recommendations
docker-compose run --rm recommendation-engine --limit 50

# Generate 200 recommendations
docker-compose run --rm recommendation-engine --limit 200
```

### Using Python Directly

```bash
cd recommendation-engine

# Install dependencies
pip install -r requirements.txt

# Run with defaults
python generate_recommendations.py

# Run with custom limit
python generate_recommendations.py --limit 75
```

### Environment Variables

The service connects to both databases:

**Movies DB (user data)**:
- `MOVIES_DB_HOST` (default: localhost)
- `MOVIES_DB_PORT` (default: 5448)
- `MOVIES_DB_NAME` (default: movies)
- `MOVIES_DB_USER` (default: movies)
- `MOVIES_DB_PASSWORD` (default: movies)

**IMDB DB (reference data)**:
- `IMDB_DB_HOST` (default: localhost)
- `IMDB_DB_PORT` (default: 5450)
- `IMDB_DB_NAME` (default: imdb)
- `IMDB_DB_USER` (default: imdb)
- `IMDB_DB_PASSWORD` (default: imdb)

## Scheduling

### Run Daily via Cron

```bash
# Add to crontab (run daily at 3 AM)
0 3 * * * cd /path/to/movies && docker-compose run --rm recommendation-engine
```

### Run Weekly

```bash
# Run every Sunday at 2 AM
0 2 * * 0 cd /path/to/movies && docker-compose run --rm recommendation-engine --limit 100
```

## Output Example

```
============================================================
Starting Movie Recommendation Engine
============================================================
Analyzing user preferences...
Found 106 watched movies
Using 106 highly-rated/ranked movies for preference extraction
Found 0 favorite actors
Found 0 favorite directors
Found 16 favorite genres
Finding candidate movies...
Found 1000 movies with favorite genres
Total unique candidates: 999
Scoring 999 candidate movies...
Scored 410 movies with meaningful scores
Saving 50 recommendations to database...
✓ Recommendations saved successfully
============================================================
✓ Successfully generated 50 recommendations
Duration: 0.44 seconds
============================================================

Top 10 Recommendations:
1. Josh (2000) - Score: 9.0
   Matches your preferences
2. Igra na milliony (1991) - Score: 9.0
   Matches your preferences
...
```

## Database Schema

The service creates a `recommendation` table:

```sql
CREATE TABLE recommendation (
    id SERIAL PRIMARY KEY,
    imdb_id VARCHAR(20) NOT NULL UNIQUE,
    recommendation_score DOUBLE PRECISION NOT NULL,
    recommendation_reason TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    is_dismissed BOOLEAN DEFAULT FALSE
);
```

## Architecture

- **Language**: Python 3.11
- **Dependencies**: psycopg2-binary (PostgreSQL adapter)
- **Runtime**: Runs once and exits (batch job)
- **Databases**: Reads from both movies-db and imdb-db
- **Table Creation**: Auto-creates `recommendation` table if missing
- **Data Management**: Clears old recommendations before saving new ones

## Troubleshooting

### "No watched movies found"
- Make sure you have movies in the `watched` table with `personal_rating` set

### "No candidate movies found"
- Check that the IMDB database is populated with movie data
- Verify the `title_principals`, `name_basics`, and `title_basics` tables exist

### Connection Errors
- Verify database containers are running: `docker-compose ps`
- Check environment variables match your database configuration

## Future Enhancements

- Support for custom weights (actor vs. director vs. genre preferences)
- Time-based filtering (only recommend recent movies)
- Collaborative filtering (recommend movies similar users liked)
- Integration with external APIs for more metadata
