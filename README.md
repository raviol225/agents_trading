# AI Trading Desk

Système de trading algorithmique qui reçoit les alertes TradingView, les analyse avec 7 agents Claude en parallèle, et envoie les signaux sur Telegram avec boutons de confirmation.

## Architecture

```
TradingView (Pine Script)
    │  webhook HTTPS
    ▼
FastAPI Backend
    ├── 5 agents spécialistes (Claude CLI) ──► votes pondérés
    ├── DecisionAgent (Claude CLI) ──────────► BUY / SELL / NO_TRADE
    ├── RiskManagement ──────────────────────► SL / TP / taille position
    └── Paper Broker ────────────────────────► simulation + monitor SL/TP
    │
    ▼
Telegram Bot
    └── Signal + boutons [✅ Prendre] [❌ Ignorer]
```

## Prérequis

- **Python 3.11+**
- **[Claude Code CLI](https://claude.ai/code)** installé et authentifié (`claude` disponible dans le PATH)
- **Compte Telegram** + bot créé via [@BotFather](https://t.me/BotFather)
- **Compte TradingView** (gratuit suffit)
- **[ngrok](https://ngrok.com)** pour exposer le serveur local (ou un VPS)

## Installation

```bash
# 1. Cloner le repo
git clone https://github.com/raviol225/agents_trading.git
cd agents_trading

# 2. Créer un environnement virtuel
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate

# 3. Installer les dépendances
pip install -r requirements.txt
```

## Configuration

```bash
# Copier le template de configuration
cp .env.example .env
```

Editer `.env` et remplir **au minimum** :

```env
# Token de ton bot Telegram (obtenu via @BotFather)
TELEGRAM_BOT_TOKEN=123456789:AAxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

# Ton chat ID Telegram (obtenu via @userinfobot)
TELEGRAM_CHAT_ID=123456789

# Secret webhook — générer avec :
# python -c "import secrets; print(secrets.token_hex(32))"
WEBHOOK_SECRET=ton-secret-fort-ici

# Capital de trading en USD
DEFAULT_ACCOUNT_BALANCE=1000.0
```

## Lancer le serveur

```bash
# Windows (double-clic ou terminal)
start_bot.bat

# Ou directement
python main.py
```

Le serveur démarre sur `http://localhost:8000`.

## Exposer avec ngrok

TradingView a besoin d'une URL HTTPS publique pour envoyer les webhooks.

```bash
# URL temporaire (change à chaque redémarrage)
ngrok http 8000

# URL fixe (recommandé — créer un compte ngrok gratuit)
ngrok http 8000 --domain=ton-nom.ngrok-free.app
```

Copier l'URL HTTPS affichée par ngrok, ex : `https://abc123.ngrok-free.app`

## Configuration TradingView

### 1. Ajouter le Pine Script

- Ouvrir l'éditeur Pine dans TradingView
- Coller le contenu de `pine_script/webhook_sender.pine`
- **Sauvegarder** → **Ajouter au graphique**

### 2. Créer une alerte

| Champ | Valeur |
|-------|--------|
| Condition | `AI Trading Desk - Webhook Sender` → `Tout appel de la fonction alert` |
| Intervalle | Timeframe de ton graphique |
| Notifications | Webhook URL : `https://TON-URL-NGROK/webhook/tradingview` |
| Message | *(laisser vide — le payload est construit par le script)* |

Ajouter le header dans TradingView :
```
X-Webhook-Secret: ton-secret-fort-ici   ← même valeur que WEBHOOK_SECRET dans .env
```

### 3. Utilisation

- **Analyse automatique** : se déclenche à chaque clôture de bougie
- **Analyse manuelle** : cocher la case `▶ ENVOYER ANALYSE MAINTENANT` dans les paramètres de l'indicateur

## Capture d'écran automatique

Pour que l'agent de vision analyse le graphique TradingView :

```env
SCREENSHOT_ENABLED=true
SCREENSHOT_MONITOR=1   # numéro de ton moniteur (1 = principal)
```

TradingView doit être visible à l'écran au moment de l'analyse.

Pour trouver le bon numéro de moniteur :
```python
python -c "import mss; [print(f'Monitor {i}: {m}') for i, m in enumerate(mss.mss().monitors)]"
```

## Auto-exécution (paper trading)

```env
AUTO_TRADE_ENABLED=true
AUTO_TRADE_MIN_CONFIDENCE=0.85   # seuil de confiance (0.0 – 1.0)
```

Quand la confiance dépasse le seuil, le trade est passé automatiquement sur le broker paper.
Le monitor vérifie SL/TP toutes les 30 secondes et notifie sur Telegram.

### Passer au live

Implémenter `services/base_broker.py` pour ton exchange et changer **une seule ligne** dans `api/dependencies.py` :

```python
def get_broker() -> BaseBroker:
    return PaperBroker(...)       # ← remplacer par BinanceBroker(...) par exemple
```

## Commandes Telegram

| Commande | Description |
|----------|-------------|
| `/analyse BTCUSDT 1H` | Analyse live à la demande |
| `/analyse EURUSD 4H pre_session` | Outlook pré-session (marché fermé) |

## Structure du projet

```
├── agents/          # 7 agents Claude (spécialistes + décision + risque)
├── api/             # Routes FastAPI (webhook, analysis)
├── models/          # Modèles Pydantic (signal, order, webhook)
├── security/        # Auth HMAC, rate limiting, middleware
├── services/        # Orchestrateur, Telegram, broker, monitor
├── storage/         # Persistence signaux et positions (JSON)
├── pine_script/     # Script TradingView à copier
├── .env.example     # Template de configuration
└── main.py          # Point d'entrée
```

## Variables d'environnement

Voir `.env.example` pour la liste complète avec descriptions.
