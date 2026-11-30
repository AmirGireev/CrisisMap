# Einstiegspunkt der API (FastAPI). Lädt die .env, erlaubt Zugriff vom Frontend
# (localhost:3000) und bietet vorerst nur den Test-Endpunkt /health.
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

# Keys (FIRMS, Gemini) bleiben nur im Backend
load_dotenv()

app = FastAPI(title='WildGuard API')

# Nur das lokale Frontend darf die API aufrufen
app.add_middleware(
    CORSMiddleware,
    allow_origins=['http://localhost:3000'],
    allow_methods=['*'],
    allow_headers=['*'],
)


@app.get('/health')
def health():
    # Lebenszeichen: zeigt, dass der Server läuft
    return {'ok': True}
