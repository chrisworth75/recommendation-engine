#!/usr/bin/env python3
"""
Standalone Movie Recommendation Engine

This service analyzes user watch history (ratings and rankings) and generates
personalized movie recommendations. It runs independently as a batch job.

Usage:
    python generate_recommendations.py [--limit N]
    docker run recommendation-engine [--limit N]
"""

import os
import sys
import argparse
import logging
from datetime import datetime
from collections import defaultdict
import psycopg2
from psycopg2.extras import RealDictCursor

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class RecommendationEngine:
    """Generates movie recommendations based on user preferences"""

    def __init__(self):
        """Initialize database connections"""
        self.movies_conn = self._connect_movies_db()
        self.imdb_conn = self._connect_imdb_db()

    def _connect_movies_db(self):
        """Connect to movies database (user data)"""
        return psycopg2.connect(
            host=os.getenv('MOVIES_DB_HOST', 'localhost'),
            port=os.getenv('MOVIES_DB_PORT', '5448'),
            database=os.getenv('MOVIES_DB_NAME', 'movies'),
            user=os.getenv('MOVIES_DB_USER', 'movies'),
            password=os.getenv('MOVIES_DB_PASSWORD', 'movies')
        )

    def _connect_imdb_db(self):
        """Connect to IMDB database (reference data)"""
        return psycopg2.connect(
            host=os.getenv('IMDB_DB_HOST', 'localhost'),
            port=os.getenv('IMDB_DB_PORT', '5450'),
            database=os.getenv('IMDB_DB_NAME', 'imdb'),
            user=os.getenv('IMDB_DB_USER', 'imdb'),
            password=os.getenv('IMDB_DB_PASSWORD', 'imdb')
        )

    def get_user_preferences(self):
        """
        Analyze user's watched movies to extract preferences

        Returns:
            dict with favorite_actors, favorite_directors, favorite_genres,
            watched_movie_ids
        """
        logger.info("Analyzing user preferences...")

        with self.movies_conn.cursor(cursor_factory=RealDictCursor) as cur:
            # Get all watched movies with ratings and rankings
            # Higher rankings (1-10) and ratings (8-10) indicate strong preferences
            cur.execute("""
                SELECT
                    imdb_id,
                    personal_rating,
                    ranking,
                    watch_date
                FROM watched
                WHERE personal_rating IS NOT NULL
                ORDER BY
                    CASE WHEN ranking IS NOT NULL THEN ranking ELSE 999999 END ASC,
                    personal_rating DESC
            """)
            watched_movies = cur.fetchall()

        if not watched_movies:
            logger.warning("No watched movies found. Cannot generate recommendations.")
            return None

        logger.info(f"Found {len(watched_movies)} watched movies")

        # Get top movies for preference extraction
        # Top 20 ranked movies OR movies with rating >= 8
        top_movies = [
            m for m in watched_movies
            if (m['ranking'] and m['ranking'] <= 20) or (m['personal_rating'] and m['personal_rating'] >= 8)
        ]

        logger.info(f"Using {len(top_movies)} highly-rated/ranked movies for preference extraction")

        if not top_movies:
            # Fallback: use top 10 by rating
            top_movies = sorted(watched_movies, key=lambda x: x['personal_rating'] or 0, reverse=True)[:10]
            logger.info(f"Fallback: using top {len(top_movies)} movies by rating")

        # Extract actors, directors, and genres from top movies
        top_movie_ids = [m['imdb_id'] for m in top_movies]

        preferences = {
            'favorite_actors': self._get_actors_from_movies(top_movie_ids),
            'favorite_directors': self._get_directors_from_movies(top_movie_ids),
            'favorite_genres': self._get_genres_from_movies(top_movie_ids),
            'watched_movie_ids': set(m['imdb_id'] for m in watched_movies),
            'top_movies': top_movies
        }

        logger.info(f"Found {len(preferences['favorite_actors'])} favorite actors")
        logger.info(f"Found {len(preferences['favorite_directors'])} favorite directors")
        logger.info(f"Found {len(preferences['favorite_genres'])} favorite genres")

        return preferences

    def _get_actors_from_movies(self, movie_ids):
        """Get actors from a list of movies"""
        if not movie_ids:
            return []

        with self.imdb_conn.cursor(cursor_factory=RealDictCursor) as cur:
            # Get top-billed actors (ordering <= 3 means main cast)
            cur.execute("""
                SELECT DISTINCT
                    tp.nconst as actor_id,
                    nb.primary_name as actor_name,
                    COUNT(*) as movie_count
                FROM title_principals tp
                JOIN name_basics nb ON tp.nconst = nb.nconst
                WHERE tp.tconst = ANY(%s)
                AND tp.category IN ('actor', 'actress')
                AND tp.ordering <= 3
                GROUP BY tp.nconst, nb.primary_name
                ORDER BY movie_count DESC
                LIMIT 20
            """, (movie_ids,))
            return cur.fetchall()

    def _get_directors_from_movies(self, movie_ids):
        """Get directors from a list of movies"""
        if not movie_ids:
            return []

        with self.imdb_conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT DISTINCT
                    tp.nconst as director_id,
                    nb.primary_name as director_name,
                    COUNT(*) as movie_count
                FROM title_principals tp
                JOIN name_basics nb ON tp.nconst = nb.nconst
                WHERE tp.tconst = ANY(%s)
                AND tp.category = 'director'
                GROUP BY tp.nconst, nb.primary_name
                ORDER BY movie_count DESC
                LIMIT 10
            """, (movie_ids,))
            return cur.fetchall()

    def _get_genres_from_movies(self, movie_ids):
        """Get genres from a list of movies"""
        if not movie_ids:
            return []

        with self.imdb_conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT genres
                FROM title_basics
                WHERE tconst = ANY(%s)
                AND genres IS NOT NULL
            """, (movie_ids,))

            # Count genre occurrences
            genre_counts = defaultdict(int)
            for row in cur.fetchall():
                if row['genres']:
                    for genre in row['genres'].split(','):
                        genre = genre.strip()
                        if genre:
                            genre_counts[genre] += 1

            # Return genres sorted by frequency
            return [
                {'genre': genre, 'count': count}
                for genre, count in sorted(genre_counts.items(), key=lambda x: x[1], reverse=True)
            ]

    def find_candidate_movies(self, preferences, limit=500):
        """
        Find candidate movies based on user preferences

        Args:
            preferences: User preferences dict
            limit: Maximum number of candidates to return
        """
        logger.info("Finding candidate movies...")

        actor_ids = [a['actor_id'] for a in preferences['favorite_actors']]
        director_ids = [d['director_id'] for d in preferences['favorite_directors']]
        favorite_genres = [g['genre'] for g in preferences['favorite_genres'][:5]]  # Top 5 genres

        candidates = set()

        with self.imdb_conn.cursor(cursor_factory=RealDictCursor) as cur:
            # Find movies with favorite actors
            if actor_ids:
                cur.execute("""
                    SELECT DISTINCT tp.tconst
                    FROM title_principals tp
                    WHERE tp.nconst = ANY(%s)
                    AND tp.category IN ('actor', 'actress')
                    LIMIT %s
                """, (actor_ids, limit))
                actor_movies = [row['tconst'] for row in cur.fetchall()]
                candidates.update(actor_movies)
                logger.info(f"Found {len(actor_movies)} movies with favorite actors")

            # Find movies with favorite directors
            if director_ids:
                cur.execute("""
                    SELECT DISTINCT tp.tconst
                    FROM title_principals tp
                    WHERE tp.nconst = ANY(%s)
                    AND tp.category = 'director'
                    LIMIT %s
                """, (director_ids, limit))
                director_movies = [row['tconst'] for row in cur.fetchall()]
                candidates.update(director_movies)
                logger.info(f"Found {len(director_movies)} movies with favorite directors")

            # Find movies with favorite genres
            if favorite_genres:
                genre_pattern = '|'.join(favorite_genres)
                cur.execute("""
                    SELECT tconst
                    FROM title_basics
                    WHERE genres ~ %s
                    AND start_year >= 1950
                    LIMIT %s
                """, (genre_pattern, limit))
                genre_movies = [row['tconst'] for row in cur.fetchall()]
                candidates.update(genre_movies)
                logger.info(f"Found {len(genre_movies)} movies with favorite genres")

        # Remove already watched movies
        candidates -= preferences['watched_movie_ids']

        logger.info(f"Total unique candidates: {len(candidates)}")
        return list(candidates)

    def score_candidates(self, candidates, preferences):
        """
        Score each candidate movie based on how well it matches preferences

        Scoring algorithm:
        - Favorite actor match: +10 points per actor
        - Favorite director match: +15 points per director
        - Favorite genre match: +3 points per genre
        - IMDB rating bonus: (rating - 6.0) * 2
        - Higher vote count: log10(votes) / 2
        """
        logger.info(f"Scoring {len(candidates)} candidate movies...")

        if not candidates:
            return []

        actor_ids = set(a['actor_id'] for a in preferences['favorite_actors'])
        director_ids = set(d['director_id'] for d in preferences['favorite_directors'])
        favorite_genres = set(g['genre'] for g in preferences['favorite_genres'][:10])

        scored_movies = []

        with self.imdb_conn.cursor(cursor_factory=RealDictCursor) as cur:
            # Get movie details in batches
            batch_size = 100
            for i in range(0, len(candidates), batch_size):
                batch = candidates[i:i + batch_size]

                # Get basic info and ratings
                cur.execute("""
                    SELECT
                        tb.tconst,
                        tb.primary_title,
                        tb.start_year,
                        tb.runtime_minutes,
                        tb.genres,
                        tr.average_rating,
                        tr.num_votes
                    FROM title_basics tb
                    LEFT JOIN title_ratings tr ON tb.tconst = tr.tconst
                    WHERE tb.tconst = ANY(%s)
                    AND tb.title_type = 'movie'
                """, (batch,))

                movies = cur.fetchall()

                for movie in movies:
                    score = 0.0
                    reasons = []

                    # Get actors for this movie
                    cur.execute("""
                        SELECT tp.nconst, nb.primary_name
                        FROM title_principals tp
                        JOIN name_basics nb ON tp.nconst = nb.nconst
                        WHERE tp.tconst = %s
                        AND tp.category IN ('actor', 'actress')
                        AND tp.ordering <= 5
                    """, (movie['tconst'],))
                    movie_actors = cur.fetchall()

                    matching_actors = [
                        a['primary_name'] for a in movie_actors
                        if a['nconst'] in actor_ids
                    ]

                    if matching_actors:
                        score += len(matching_actors) * 10
                        reasons.append(f"Stars {', '.join(matching_actors[:2])}")

                    # Get directors for this movie
                    cur.execute("""
                        SELECT tp.nconst, nb.primary_name
                        FROM title_principals tp
                        JOIN name_basics nb ON tp.nconst = nb.nconst
                        WHERE tp.tconst = %s
                        AND tp.category = 'director'
                    """, (movie['tconst'],))
                    movie_directors = cur.fetchall()

                    matching_directors = [
                        d['primary_name'] for d in movie_directors
                        if d['nconst'] in director_ids
                    ]

                    if matching_directors:
                        score += len(matching_directors) * 15
                        reasons.append(f"Directed by {', '.join(matching_directors)}")

                    # Genre scoring
                    if movie['genres']:
                        movie_genres = set(g.strip() for g in movie['genres'].split(','))
                        matching_genres = movie_genres & favorite_genres
                        if matching_genres:
                            score += len(matching_genres) * 3

                    # IMDB rating bonus
                    if movie['average_rating']:
                        rating_bonus = (movie['average_rating'] - 6.0) * 2
                        score += max(0, rating_bonus)
                        if movie['average_rating'] >= 7.5:
                            reasons.append(f"Highly rated ({movie['average_rating']:.1f}/10)")

                    # Vote count bonus (popularity)
                    if movie['num_votes'] and movie['num_votes'] > 1000:
                        import math
                        vote_bonus = math.log10(movie['num_votes']) / 2
                        score += vote_bonus

                    # Only keep movies with a meaningful score
                    if score > 5:
                        scored_movies.append({
                            'tconst': movie['tconst'],
                            'title': movie['primary_title'],
                            'year': movie['start_year'],
                            'runtime': movie['runtime_minutes'],
                            'genres': movie['genres'],
                            'rating': movie['average_rating'],
                            'votes': movie['num_votes'],
                            'score': score,
                            'reason': '. '.join(reasons) if reasons else 'Matches your preferences'
                        })

        # Sort by score
        scored_movies.sort(key=lambda x: x['score'], reverse=True)

        logger.info(f"Scored {len(scored_movies)} movies with meaningful scores")
        return scored_movies

    def save_recommendations(self, recommendations):
        """Save recommendations to database"""
        logger.info(f"Saving {len(recommendations)} recommendations to database...")

        with self.movies_conn.cursor() as cur:
            # Create table if it doesn't exist
            cur.execute("""
                CREATE TABLE IF NOT EXISTS recommendation (
                    id SERIAL PRIMARY KEY,
                    imdb_id VARCHAR(20) NOT NULL UNIQUE,
                    recommendation_score DOUBLE PRECISION NOT NULL,
                    recommendation_reason TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    is_dismissed BOOLEAN DEFAULT FALSE
                )
            """)

            # Clear old recommendations
            cur.execute("DELETE FROM recommendation")

            # Insert new recommendations
            for rec in recommendations:
                cur.execute("""
                    INSERT INTO recommendation (imdb_id, recommendation_score, recommendation_reason)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (imdb_id) DO UPDATE
                    SET recommendation_score = EXCLUDED.recommendation_score,
                        recommendation_reason = EXCLUDED.recommendation_reason,
                        created_at = CURRENT_TIMESTAMP
                """, (rec['tconst'], rec['score'], rec['reason']))

            self.movies_conn.commit()

        logger.info("✓ Recommendations saved successfully")

    def generate(self, output_limit=100):
        """
        Main method to generate recommendations

        Args:
            output_limit: Number of recommendations to save
        """
        logger.info("=" * 60)
        logger.info("Starting Movie Recommendation Engine")
        logger.info("=" * 60)

        start_time = datetime.now()

        try:
            # Step 1: Analyze user preferences
            preferences = self.get_user_preferences()
            if not preferences:
                logger.error("Cannot generate recommendations without user data")
                return False

            # Step 2: Find candidate movies
            candidates = self.find_candidate_movies(preferences, limit=1000)
            if not candidates:
                logger.warning("No candidate movies found")
                return False

            # Step 3: Score candidates
            scored_movies = self.score_candidates(candidates, preferences)
            if not scored_movies:
                logger.warning("No movies scored highly enough for recommendations")
                return False

            # Step 4: Take top N recommendations
            top_recommendations = scored_movies[:output_limit]

            # Step 5: Save to database
            self.save_recommendations(top_recommendations)

            # Print summary
            duration = (datetime.now() - start_time).total_seconds()
            logger.info("=" * 60)
            logger.info(f"✓ Successfully generated {len(top_recommendations)} recommendations")
            logger.info(f"Duration: {duration:.2f} seconds")
            logger.info("=" * 60)

            # Show top 10
            logger.info("\nTop 10 Recommendations:")
            for i, rec in enumerate(top_recommendations[:10], 1):
                logger.info(f"{i}. {rec['title']} ({rec['year']}) - Score: {rec['score']:.1f}")
                logger.info(f"   {rec['reason']}")

            return True

        except Exception as e:
            logger.error(f"Error generating recommendations: {e}", exc_info=True)
            return False

        finally:
            self.movies_conn.close()
            self.imdb_conn.close()


def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(description='Generate movie recommendations')
    parser.add_argument('--limit', type=int, default=100,
                       help='Number of recommendations to generate (default: 100)')
    args = parser.parse_args()

    engine = RecommendationEngine()
    success = engine.generate(output_limit=args.limit)

    sys.exit(0 if success else 1)


if __name__ == '__main__':
    main()
