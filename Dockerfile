FROM python:3.11-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the recommendation engine script
COPY generate_recommendations.py .

# Make script executable
RUN chmod +x generate_recommendations.py

# Run the recommendation engine and exit
ENTRYPOINT ["python", "generate_recommendations.py"]
CMD ["--limit", "100"]
