# Scraper Serie C

1. Carica tutto il contenuto in un repository GitHub (inclusa la cartella `.github`).
2. Actions → "Scraping Serie C" → Run workflow (prova manuale).
3. Risultati in `data/classifiche.json`, `data/partite.json`, `logos/`.

Se il run fallisce, scarica l'artifact `debug`: se contiene una pagina di verifica
anti-bot, il sito sta bloccando i server di GitHub. Puoi eseguire sul tuo PC:

    pip install -r requirements.txt
    playwright install chromium
    python scraper.py

## Avvio automatico con cron-job.org

### 1. Token GitHub
GitHub → Settings → Developer settings → Fine-grained tokens → Generate new token.
Repository access: solo questo repository. Permissions → Actions: **Read and write**.
Annota la scadenza: quando il token scade il job smette di funzionare.

### 2. Cronjob
Su cron-job.org → Create cronjob:

- URL: `https://api.github.com/repos/UTENTE/REPO/actions/workflows/seriec.yml/dispatches`
- Schedule: ogni 3 ore (fuso Europe/Rome), o come preferisci
- Advanced → Request method: **POST**
- Headers:
  - `Authorization`: `Bearer IL_TUO_TOKEN`
  - `Accept`: `application/vnd.github+json`
  - `Content-Type`: `application/json`
- Request body: `{"ref":"main"}`

Sostituisci UTENTE e REPO (e `main`, se il tuo branch si chiama diversamente).
Con "Test run" la risposta attesa è 204 (o 200) e in Actions compare una nuova esecuzione.
Il token va solo su cron-job.org, mai nei file del repository.
