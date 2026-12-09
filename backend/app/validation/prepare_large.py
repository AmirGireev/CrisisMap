# Lädt einmal die großen Brände (ab 1000 ha, höchstens 48 Std. Dauer) für den zweiten Test und schreibt data/validation/benchmark_large.json.
import os
import sys

from app.validation import prepare_benchmark as pb

HERE = os.path.dirname(__file__)
WHERE = 'AreaHaPoly>=1000 AND Duracao_m>=180 AND Duracao_m<=2880 AND AreaHaPoly<=1000000'
OUT = os.path.join(HERE, '..', '..', 'data', 'validation', 'benchmark_large.json')
CACHE = os.path.join(HERE, '..', '..', 'data', 'raw', 'benchmark_large')


# Einstellungen für große Brände
def configure():
    pb.WHERE = WHERE
    pb.LIMIT = 200
    pb.MAX_HOURS = 36
    pb.WIND_HOURS = 40
    pb.MODELS = ['best_match']
    # Ohne 2017
    pb.LAYERS = {y: l for y, l in pb.LAYERS.items() if y != 2017}


if __name__ == '__main__':
    from dotenv import load_dotenv
    load_dotenv()
    if not os.environ.get('FIRMS_MAP_KEY'):
        sys.exit('FIRMS_MAP_KEY fehlt in backend/.env')
    configure()
    pb.convert(dst=OUT, cache=CACHE)
