# Header scanner sidecar — fetches target sites server-side so the browser
# page can grade them without CORS restrictions.
FROM python:3-alpine

WORKDIR /app
COPY server.py .

EXPOSE 8000

CMD ["python", "-u", "server.py"]
