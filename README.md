# Télématique industrielle I-IoT — LoRaWAN / ChirpStack / MQTT / Python

**Projet tutoré GSI 3 — ENICarthage, année universitaire 2026/2027**
Mahdi BEN MOUSSA · Chahd REGUEZ · Yesmine AOUNALLAH — Encadrant : Prof. Montassar NAJARI

Surveillance vibratoire de roulements en mode **100 % simulé** : seule la radio LoRa est émulée.
Le protocole LoRaWAN (OTAA, AES-128, MIC, FCnt), le serveur ChirpStack, MQTT et toute l'analyse sont réels.

📄 Rapport complet : [`docs/Rapport_Projet_IIoT_GSI3.pdf`](docs/Rapport_Projet_IIoT_GSI3.pdf)

---

## Sommaire
1. [Architecture](#1-architecture)
2. [Arborescence](#2-arborescence)
3. [Prérequis](#3-prérequis)
4. [Installation pas à pas](#4-installation-pas-à-pas)
5. [Configuration de ChirpStack](#5-configuration-de-chirpstack)
6. [Configuration du nœud](#6-configuration-du-nœud)
7. [Lancer le projet](#7-lancer-le-projet)
8. [Scénario de démonstration](#8-scénario-de-démonstration)
9. [Choix techniques](#9-choix-techniques)
10. [Dépannage (résumé)](#10-dépannage-résumé)

---

## 1. Architecture

```
 Couche 1          Couche 2              Couche 3 (Docker)                     Couche 4               Couche 5
┌──────────┐ UDP  ┌──────────┐ UDP  ┌─────────────────┐ MQTT ┌───────────┐ MQTT ┌──────────────┐ SQLite ┌───────────┐
│ node.py  │─────▶│gateway.py│─────▶│ Gateway Bridge  │─────▶│ ChirpStack│─────▶│ processor.py │───────▶│ Streamlit │
│ CWRU .mat│      │ Semtech  │ 1700 │  UDP → MQTT     │      │ NS/AS/JS  │ 1883 │ features,    │iiot.db │ dashboard │
│ OTAA AES │      │  UDP     │      └─────────────────┘      └───────────┘      │ rules        │        │  :8501    │
└──────────┘      └──────────┘          Mosquitto · PostgreSQL · Redis          └──────────────┘        └───────────┘
```

| Lien | Protocole | Contenu |
|---|---|---|
| Nœud → passerelle | radio LoRa simulée, 868,1 MHz, SF7BW125 | trame LoRaWAN 221 o, chiffrée et signée |
| Passerelle → Gateway Bridge | UDP 1700 (Semtech) | même trame en base64 + RSSI/SNR |
| Gateway Bridge ↔ ChirpStack | MQTT `eu868/gateway/<id>/...` | trame encore chiffrée |
| ChirpStack → application | MQTT `application/+/device/+/event/up` | données déchiffrées (JSON) |
| Application → abonnés | MQTT `iiot/machine/<id>/features` et `/alarm` | indicateurs et alarmes |
| Application → dashboard | SQLite `iiot.db` | mesures, spectres, alarmes, état |

---

## 2. Arborescence

```
projet-iiot/
├── node_sim/                  # Couches 1-2 : nœud et passerelle simulés
│   ├── lorawan.py             #   pile LoRaWAN 1.0.3 : join OTAA, AES-128, AES-CMAC
│   ├── gateway.py             #   passerelle virtuelle (packet forwarder Semtech UDP)
│   ├── node.py                #   rejoue les fichiers CWRU, scénario --demo
│   └── config.example.json    #   modèle de configuration (à copier en config.json)
├── analysis/                  # Couche 4 : traitement
│   ├── payload.py             #   format des trames (en-tête 8 o + 100 échantillons)
│   ├── features.py            #   RMS, crête, kurtosis, FFT, spectre d'enveloppe
│   ├── rules.py               #   moteur de règles (seuils, fenêtre glissante, hystérésis)
│   ├── processor.py           #   abonné MQTT → analyse → SQLite + republication
│   └── test_offline.py        #   validation sans réseau
├── dashboard/
│   └── app.py                 # Couche 5 : tableau de bord Streamlit + Plotly
├── data/                      # fichiers CWRU .mat (non versionnés)
├── docs/                      # rapport PDF
├── requirements.txt
└── README.md
```

> `chirpstack-docker/` (couche 3) n'est pas versionné : il est cloné depuis le dépôt officiel (étape 4.4).

---

## 3. Prérequis

| Outil | Version testée | Vérification |
|---|---|---|
| Windows 10/11 | — | — |
| WSL2 | — | `wsl --status` |
| Docker Desktop | 4.x | `docker --version` et `docker compose version` |
| Python | **3.12** | `py -3.12 --version` |
| Git | 2.x | `git --version` |

> ⚠️ Si vous avez ESP-IDF installé, la commande `python` peut lancer **son** Python (3.11). Utilisez `py -3.12` pour créer l'environnement virtuel, puis travaillez toujours avec le venv activé.

---

## 4. Installation pas à pas

Toutes les commandes sont à exécuter dans **PowerShell**.

### 4.1 Installer WSL2 (si Docker le demande)
```powershell
wsl --install
```
Redémarrer le PC, puis lancer **Docker Desktop** et attendre l'icône verte « Engine running ».

### 4.2 Récupérer le projet
```powershell
cd $env:USERPROFILE\Documents
git clone https://github.com/<pseudo>/projet-iiot-lorawan.git
cd projet-iiot-lorawan
```

### 4.3 Créer l'environnement Python
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```
> Si PowerShell refuse d'activer le venv : `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`
> Si la connexion est lente : `pip install --default-timeout=600 --retries 10 --no-cache-dir -r requirements.txt`

### 4.4 Installer et lancer ChirpStack
```powershell
git clone https://github.com/chirpstack/chirpstack-docker.git
cd chirpstack-docker
docker compose up -d
docker compose ps
cd ..
```
`docker compose ps` doit afficher **7 conteneurs** en état `running` :

| Conteneur | Port | Rôle |
|---|---|---|
| chirpstack | 8080 | serveur LoRaWAN + interface web |
| chirpstack-gateway-bridge | 1700/UDP | traduit l'UDP Semtech en MQTT |
| mosquitto | 1883 | broker MQTT |
| postgres | interne | configuration : passerelle, profils, devices, clés |
| redis | interne | temps réel : déduplication, métriques |
| gateway-bridge-basicstation | 3001 | non utilisé |
| rest-api | 8090 | non utilisé |

### 4.5 Télécharger les données CWRU
Sur https://engineering.case.edu/bearingdatacenter (« 12k Drive End Bearing Fault Data », charge 0 HP), télécharger dans `data/` :

| Fichier | État |
|---|---|
| `97.mat` | roulement sain |
| `105.mat` | défaut bague intérieure 0,007" |
| `130.mat` | défaut bague extérieure 0,007" |

### 4.6 Vérifier l'analyse sans réseau
```powershell
python analysis\test_offline.py
```
Résultat attendu : aucune alarme sur `97.mat`, alarme `env_BPFI` sur `105.mat`, alarme `env_BPFO` sur `130.mat`.

---

## 5. Configuration de ChirpStack

Ouvrir http://localhost:8080 (identifiants : `admin` / `admin`).

1. **Gateways → Add gateway**
   - Name : `gateway-virtuelle`
   - Gateway ID : `0102030405060708`
2. **Device profiles → Add device profile**
   - Name : `cwru-bearing-sensor`
   - Region : `EU868` · MAC version : `LoRaWAN 1.0.3` · Regional parameters : `RP002-1.0.3`
   - Onglet **Join (OTAA/ABP)** : cocher **Device supports OTAA**
3. **Applications → Add application** : `iiot-monitoring`
4. Dans l'application : **Add device**
   - Name : `bearing-01`
   - Device EUI : cliquer sur l'icône pour en générer un → **le noter**
   - Join EUI : `0000000000000000`
   - Device profile : `cwru-bearing-sensor`
5. Onglet **OTAA keys** du device : générer l'**Application key** → **la noter** → Submit

---

## 6. Configuration du nœud

```powershell
Copy-Item node_sim\config.example.json node_sim\config.json
notepad node_sim\config.json
```
Remplacer `dev_eui` et `app_key` par les valeurs notées à l'étape 5 :

```json
{
  "server_host": "127.0.0.1",
  "server_port": 1700,
  "gateway_eui": "0102030405060708",
  "dev_eui": "<DevEUI de ChirpStack>",
  "join_eui": "0000000000000000",
  "app_key": "<AppKey de ChirpStack>",
  "freq_mhz": 868.1,
  "datr": "SF7BW125",
  "fport": 1,
  "frame_interval_s": 0.15,
  "window_interval_s": 2.0
}
```

> 🔒 `config.json` contient la clé secrète : il est exclu par `.gitignore` et ne doit jamais être publié.

| Paramètre | Rôle |
|---|---|
| `frame_interval_s` | pause entre deux trames (démo). `0.05` = démo rapide |
| `window_interval_s` | pause entre deux fenêtres. `0` = démo rapide |

---

## 7. Lancer le projet

Guide complet, à suivre **dans l'ordre**. Chaque étape indique la commande, le résultat attendu (✅) et quoi faire en cas d'erreur (❌).

> Les étapes 4 à 6 (installation, configuration de ChirpStack, `config.json`) ne se font qu'**une seule fois**. Ensuite, à chaque lancement, on refait seulement les étapes 7.1 à 7.9.

---

### Étape 7.1 — Démarrer Docker Desktop

Lancer **Docker Desktop** depuis le menu Démarrer et attendre l'indication « Engine running » (icône verte), puis vérifier :
```powershell
docker info
```
✅ **Attendu** : un long rapport qui contient `Server Version: ...`, sans erreur.

| ❌ Erreur | Cause | Solution |
|---|---|---|
| `error during connect ... dockerDesktopLinuxEngine` ou `pipe ... cannot find the file` | Docker Desktop n'est pas encore démarré | attendre 1 minute que l'icône devienne verte, puis relancer `docker info` |
| `WSL 2 is not installed` / `WSL update required` | WSL2 absent ou ancien | PowerShell **administrateur** : `wsl --install` (ou `wsl --update`), puis redémarrer le PC |
| `Virtualization support not detected` | virtualisation désactivée | activer **Intel VT-x / AMD-V (SVM)** dans le BIOS, redémarrer |
| Docker Desktop reste bloqué sur « Starting » | moteur figé | clic droit sur l'icône → **Restart**, ou `wsl --shutdown` puis relancer Docker Desktop |

---

### Étape 7.2 — Lancer l'infrastructure ChirpStack

```powershell
cd <chemin>\projet-iiot-lorawan\chirpstack-docker
docker compose up -d
docker compose ps
cd ..
```
✅ **Attendu** : 7 conteneurs avec l'état `running` (ou `Up`) : chirpstack, gateway-bridge, gateway-bridge-basicstation, mosquitto, postgres, redis, rest-api.

| ❌ Erreur | Cause | Solution |
|---|---|---|
| `no configuration file provided: not found` | vous n'êtes pas dans le dossier `chirpstack-docker` | `cd chirpstack-docker` puis relancer |
| `Bind for 0.0.0.0:1883 failed: port is already allocated` | un **service Mosquitto Windows** utilise déjà le port 1883 | PowerShell **administrateur** : `Stop-Service mosquitto` puis `Set-Service mosquitto -StartupType Manual`, puis `docker compose up -d` |
| `port is already allocated` sur **8080** ou **1700** | un autre programme utilise le port | trouver le programme : `netstat -ano \| findstr :8080` → noter le PID → `taskkill /PID <pid> /F` |
| `TLS handshake timeout` / `pull access denied` / téléchargement très lent | connexion internet | relancer `docker compose up -d` (il reprend où il s'est arrêté) |
| un conteneur est `Restarting` ou `Exited` | erreur de démarrage | `docker compose logs chirpstack` (ou le nom du conteneur) pour lire l'erreur, puis `docker compose restart` |
| tout semble bloqué / état incohérent | données Docker corrompues | `docker compose down` puis `docker compose up -d` |

---

### Étape 7.3 — Vérifier l'interface ChirpStack

Ouvrir http://localhost:8080 et se connecter (`admin` / `admin`).

✅ **Attendu** : le tableau de bord ChirpStack ; dans **Gateways**, `gateway-virtuelle` apparaît ; dans **Applications → iiot-monitoring**, le device `bearing-01` apparaît.

| ❌ Erreur | Cause | Solution |
|---|---|---|
| la page ne charge pas | ChirpStack démarre encore | attendre 30 s et actualiser ; sinon `docker compose logs chirpstack` |
| `admin/admin` refusé | mot de passe modifié auparavant | utiliser le mot de passe choisi ; sinon recréer la base : `docker compose down -v` puis `up -d` (⚠️ efface toute la configuration : refaire la section 5) |
| la passerelle ou le device n'existent pas | première utilisation ou base effacée | faire la [section 5](#5-configuration-de-chirpstack) puis mettre à jour `config.json` ([section 6](#6-configuration-du-nœud)) |

> Il est normal que la passerelle apparaisse **hors ligne** (« Never seen ») tant que le nœud n'a pas été lancé.

---

### Étape 7.4 — Ouvrir les 3 terminaux et activer le venv

Ouvrir **3 fenêtres PowerShell**. Dans **chacune** :
```powershell
cd <chemin>\projet-iiot-lorawan
.\.venv\Scripts\Activate.ps1
python --version
```
✅ **Attendu** : l'invite commence par `(.venv)` et la version affichée est `Python 3.12.x`.

| ❌ Erreur | Cause | Solution |
|---|---|---|
| `l'exécution de scripts est désactivée sur ce système` | politique PowerShell | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` → `O` (Oui), puis réactiver |
| `.\.venv\Scripts\Activate.ps1 n'est pas reconnu` | venv absent ou mauvais dossier | vérifier le dossier avec `dir` (on doit voir `node_sim`, `analysis`...) ; si `.venv` manque : refaire l'[étape 4.3](#43-créer-lenvironnement-python) |
| l'invite est `C:\Windows\system32>` ou `C:\Users\<nom>>` | mauvais dossier de départ | `cd` vers le dossier du projet avant tout |
| `Python 3.11.x` (ESP-IDF) | venv non activé ou créé avec le mauvais Python | supprimer `.venv`, le recréer avec `py -3.12 -m venv .venv`, réinstaller les paquets |
| syntaxe `set VAR=...` ou `&&` refusée | commande **cmd** tapée dans PowerShell | utiliser la syntaxe PowerShell (`;` au lieu de `&&`) |

---

### Étape 7.5 — Terminal 1 : lancer l'analyse

```powershell
python analysis\processor.py
```
✅ **Attendu** :
```
[DB] base remise à zéro (utiliser --keep pour conserver l'historique)
[MQTT] connecté (0) -> abonnement application/+/device/+/event/up
```
puis le terminal **attend** (c'est normal : aucune donnée tant que le nœud n'est pas lancé). **Ne pas le fermer.**

| ❌ Erreur | Cause | Solution |
|---|---|---|
| `ModuleNotFoundError: No module named 'paho'` (ou `numpy`, `scipy`...) | venv non activé ou paquets non installés | activer le venv ; sinon `python -m pip install -r requirements.txt` |
| `ConnectionRefusedError: [WinError 10061]` | le broker Mosquitto (Docker) ne tourne pas | refaire l'étape 7.2 et vérifier que `mosquitto` est `running` |
| `connecté (5)` ou autre code ≠ 0 | connexion refusée par le broker | vérifier qu'on utilise bien le Mosquitto de Docker (voir ligne suivante) |
| connecté, mais plus tard **rien n'arrive** alors que le nœud envoie | deux brokers sur le port 1883 : le service Windows capte la connexion | `netstat -ano \| findstr :1883` : s'il y a 2 PID différents → `Stop-Service mosquitto` (admin), relancer processor |
| `sqlite3.OperationalError: database is locked` | `iiot.db` ouvert dans un autre logiciel (DB Browser...) | fermer ce logiciel, relancer |
| `python: can't open file 'analysis\processor.py'` | mauvais dossier | `cd` vers la racine du projet |

---

### Étape 7.6 — Terminal 2 : lancer le tableau de bord

```powershell
python -m streamlit run dashboard\app.py
```
✅ **Attendu** : `Local URL: http://localhost:8501` et le navigateur s'ouvre. La page affiche « ⏳ En attente de données… » tant que le nœud n'émet pas. **Ne pas fermer ce terminal.**

| ❌ Erreur | Cause | Solution |
|---|---|---|
| `streamlit n'est pas reconnu` | lancement sans `python -m` ou venv inactif | utiliser exactement `python -m streamlit run dashboard\app.py` |
| première fois : Streamlit demande un **e-mail** | message de bienvenue | appuyer sur **Entrée** (laisser vide) |
| `Port 8501 is already in use` | un ancien Streamlit tourne encore | fermer l'ancien terminal, ou `python -m streamlit run dashboard\app.py --server.port 8502` |
| le navigateur ne s'ouvre pas | ouverture automatique bloquée | ouvrir manuellement http://localhost:8501 |
| pare-feu Windows demande l'autorisation | première exécution de Python réseau | cliquer **Autoriser** (réseau privé) |

---

### Étape 7.7 — Terminal 3 : lancer le nœud LoRaWAN

Optionnel, pour vérifier le scénario sans réseau :
```powershell
python node_sim\node.py --demo --dry-run --windows 10
```
Puis le lancement réel :
```powershell
python node_sim\node.py --demo --windows 10
```
✅ **Attendu** :
```
[OTAA] Join-Request envoyé (DevNonce=..., tentative 1)
[OTAA] Join-Accept OK -> DevAddr=...
=== NORMAL - roulement sain (97.mat) ===
window    0 | 21 trames | FCnt=21 | T=42.0°C
window    1 | 21 trames | FCnt=42 | T=42.0°C
...
```
Et dans le **terminal 1**, une ligne par fenêtre (`M1 win    0 | RMS=0.073 Crête=... `) puis des événements `RAISE` / `CLEAR`.

Dans ChirpStack, la passerelle passe **en ligne** et le device `bearing-01` affiche les trames reçues (onglet **LoRaWAN frames**).

| ❌ Erreur | Cause | Solution |
|---|---|---|
| `FileNotFoundError: config.json` | fichier non créé | `Copy-Item node_sim\config.example.json node_sim\config.json` puis le remplir ([section 6](#6-configuration-du-nœud)) |
| `JSONDecodeError` | `config.json` mal formé (virgule, guillemet, texte PowerShell collé dedans) | ouvrir le fichier : il doit contenir **uniquement** le JSON entre `{` et `}` ; chaque ligne sauf la dernière finit par une virgule |
| `[demo] data/97.mat absent -> signal sain synthétique` (ou `105/130.mat absents`) | données CWRU absentes : la démo tourne sur un signal **synthétique** | `Ctrl+C`, télécharger les 3 fichiers dans `data/` ([étape 4.5](#45-télécharger-les-données-cwru)), relancer |
| `ValueError: non-hexadecimal number` | `app_key` mal copiée (espace, caractère en trop, longueur ≠ 32) | recopier l'AppKey depuis ChirpStack (32 caractères 0-9 a-f) |
| **le join échoue** : `tentative 1`… `tentative 5` puis `[OTAA] Échec du join` | gateway non enregistrée ou mauvais ID | vérifier dans ChirpStack que la gateway a l'ID `0102030405060708` |
| | DevEUI ou AppKey différents de ChirpStack | recopier exactement DevEUI et AppKey (32 caractères hexadécimaux, sans espace) dans `config.json` |
| | OTAA non coché dans le device profile | Device profiles → `cwru-bearing-sensor` → Join → cocher **Device supports OTAA** |
| | Gateway Bridge arrêté | `docker compose ps` : `gateway-bridge` doit être `running` (port 1700/udp) |
| | pour voir la vraie raison | ChirpStack → device `bearing-01` → onglet **Events** / **LoRaWAN frames**, ou `docker compose logs chirpstack --tail 50` |
| log ChirpStack : `DevNonce has already been used` | le fichier `node_sim/state_*.json` (mémoire du DevNonce) a été supprimé | ne jamais supprimer ce fichier ; sinon supprimer le device dans ChirpStack, le recréer et mettre la nouvelle AppKey dans `config.json` |
| le nœud envoie mais le **terminal 1 ne reçoit rien** | service Mosquitto Windows (voir étape 7.5) ou processor lancé après coup sur un autre broker | `Stop-Service mosquitto`, relancer processor puis le nœud |
| terminal 1 signale des **fenêtres incomplètes** | trames envoyées trop vite | augmenter `frame_interval_s` (≥ 0.05) dans `config.json` |

---

### Étape 7.8 — Suivre la démonstration dans le dashboard

✅ **Attendu** : le bandeau d'état change selon les phases : 🟢 NORMAL → 🔴 CRITIQUE (BPFI) → 🔴 CRITIQUE (BPFO) → 🟠 ALERTE (rms) → 🟠 ALERTE (crête) → 🟠 ALERTE (température) → 🔴 CRITIQUE (défaut multiple). Voir le [tableau des phases](#8-scénario-de-démonstration).

| ❌ Problème | Cause | Solution |
|---|---|---|
| le dashboard reste vide | aucune fenêtre complète encore reçue | attendre ~5 s (21 trames) ; vérifier que le terminal 1 affiche des fenêtres |
| état ou alarmes d'une **ancienne session** | historique conservé | arrêter processor (`Ctrl+C`) et le relancer **sans** `--keep` (la base est remise à zéro) |
| l'état ne change pas | rafraîchissement automatique désactivé | activer l'interrupteur « Rafraîchissement auto (2 s) » en haut de page |
| l'alarme apparaît avec 2–3 fenêtres de retard | comportement normal (moyenne de 3 fenêtres + 2 confirmations) | rien à faire : c'est le filtrage anti-fausses alertes |
| la démo est trop lente | pauses par défaut (≈ 5 s par fenêtre) | dans `config.json` : `"frame_interval_s": 0.05`, `"window_interval_s": 0`, et lancer avec `--windows 6` |

---

### Étape 7.9 — Arrêter proprement

1. `Ctrl+C` dans le terminal 3 (nœud), puis le terminal 2 (dashboard), puis le terminal 1 (analyse).
2. Arrêter ChirpStack :
   ```powershell
   cd chirpstack-docker ; docker compose down ; cd ..
   ```
   (`docker compose down` **conserve** la configuration ChirpStack ; **ne pas** ajouter `-v`, qui l'efface.)

---

### Commandes de diagnostic utiles

| Besoin | Commande |
|---|---|
| état des conteneurs | `docker compose ps` (dans `chirpstack-docker`) |
| logs ChirpStack | `docker compose logs chirpstack --tail 50` |
| logs Gateway Bridge | `docker compose logs chirpstack-gateway-bridge --tail 50` |
| qui utilise un port | `netstat -ano \| findstr :1883` (ou `:8080`, `:1700`, `:8501`) |
| voir tout le trafic MQTT | `docker compose exec mosquitto mosquitto_sub -t "#" -v` |
| vérifier le scénario sans réseau | `python node_sim\node.py --demo --dry-run` |
| tester l'analyse sans Docker | `python analysis\test_offline.py` |

### Options utiles

| Commande | Effet |
|---|---|
| `node.py --demo --windows 6` | démo plus courte (6 fenêtres par phase, minimum conseillé) |
| `node.py --demo --dry-run` | vérifie le scénario sans réseau |
| `node.py --mat data\97.mat data\130.mat --windows 15` | rejoue des fichiers choisis |
| `node.py --synthetic` | signal synthétique, sans fichiers CWRU |
| `processor.py --keep` | conserve l'historique précédent (sinon base remise à zéro) |
| `processor.py --tls` | MQTT sur TLS (port 8883) |

---

## 8. Scénario de démonstration

`--demo` enchaîne 7 phases (ici `--windows 10`) :

| Fenêtres | Phase | Source | État attendu |
|---|---|---|---|
| 0–9 | Roulement sain | 97.mat | 🟢 NORMAL |
| 10–19 | Bague intérieure | 105.mat | 🔴 CRITIQUE (env_BPFI) |
| 20–29 | Bague extérieure | 130.mat | 🔴 CRITIQUE (env_BPFO) |
| 30–39 | Balourd simulé | 97.mat + 29,95 Hz | 🟠 ALERTE (rms) |
| 40–49 | Chocs isolés | 97.mat + impulsion 6 × RMS | 🟠 ALERTE (crest) |
| 50–59 | Échauffement | 97.mat, 71 à 80 °C | 🟠 ALERTE (temp_c) |
| 60–69 | Défaut multiple | 105 + 130, 80 à 88 °C | 🔴 CRITIQUE (toutes) |

Le dashboard propose 4 vues : **Vue d'ensemble**, **Spectres** (FFT + enveloppe avec repères BPFO/BPFI), **Historique** (une courbe par métrique avec seuils, export CSV) et **Alarmes** (journal RAISE/CLEAR et chronologie des anomalies).

---

## 9. Choix techniques

### Trames
- Fenêtre de **2048 échantillons** à 12 kHz (0,17 s), résolution FFT **5,86 Hz**.
- Découpée en **21 trames** de 100 échantillons int16 (g × 1000) + en-tête de 8 o
  (type, machine, fenêtre, n° morceau, nb morceaux, température × 10) = **208 o** de charge utile
  (< 222 o, maximum EU868 DR5/SF7).
- Trame LoRaWAN complète : 208 + 13 (MHDR 1, DevAddr 4, FCtrl 1, FCnt 2, FPort 1, MIC 4) = **221 o**.

### Sécurité (LoRaWAN 1.0.3)
| Message | Émetteur | Clé | Opération |
|---|---|---|---|
| Join-Request | nœud | AppKey | signé (MIC AES-CMAC) |
| Join-Accept | ChirpStack | AppKey | signé puis chiffré AES |
| Trame de données | nœud | AppSKey / NwkSKey | charge chiffrée (AES-128 CTR) / trame signée (MIC) |
| Relais | passerelle | aucune | relaie sans déchiffrer |

NwkSKey et AppSKey sont dérivées des deux côtés après le join ; FCnt empêche le rejeu.

### Analyse
- RMS, facteur de crête, kurtosis, FFT (fenêtre de Hann), spectre d'enveloppe (Hilbert + FFT).
- Roulement SKF 6205 à 1797 tr/min : fr = 29,95 Hz, **BPFO = 107,4 Hz**, **BPFI = 162,2 Hz** (± 6 Hz).

### Moteur de règles
Moyenne glissante sur **3 fenêtres**, **2 dépassements consécutifs** pour déclencher, retour sous le seuil bas pour éteindre (hystérésis).

| Variable | Seuil haut | Seuil bas | Sévérité |
|---|---|---|---|
| kurtosis | 4,0 | 3,5 | CRITICAL |
| env_BPFO | 0,20 | 0,12 | CRITICAL |
| env_BPFI | 0,10 | 0,06 | CRITICAL |
| rms | 0,20 g | 0,15 g | WARNING |
| crest | 4,8 | 4,4 | WARNING |
| temp_c | 70 °C | 65 °C | WARNING |

État global : **CRITIQUE** si une règle CRITICAL est active, **ALERTE** si seule une règle WARNING l'est, **NORMAL** sinon.

### Stockage
| Base | Rôle |
|---|---|
| PostgreSQL (ChirpStack) | configuration réseau, devices, clés, sessions |
| Redis (ChirpStack) | déduplication, métriques temps réel |
| SQLite `iiot.db` (application) | tables `measures`, `spectra`, `alarms`, `state` |

---

## 10. Dépannage (résumé)

| Problème | Cause | Solution |
|---|---|---|
| `No module named numpy` | `python` lance le Python d'ESP-IDF | activer le venv `.venv` |
| Docker ne démarre pas | WSL absent | `wsl --install` puis redémarrer |
| Join OTAA en échec | gateway non enregistrée, DevEUI/AppKey faux | vérifier l'étape 5 et `config.json` |
| Join OK mais rien dans processor | un **service Mosquitto Windows** occupe aussi le port 1883 | PowerShell admin : `Stop-Service mosquitto ; Set-Service mosquitto -StartupType Manual` |
| `docker compose ps` incomplet | conteneur arrêté | `docker compose logs chirpstack` puis `docker compose up -d` |
| Dashboard affiche d'anciennes alarmes | historique conservé | relancer `processor.py` sans `--keep` |
| `iiot.db` verrouillé | fichier ouvert dans un autre logiciel | fermer DB Browser / l'explorateur |
| Démo trop lente | pauses par défaut | `frame_interval_s: 0.05`, `window_interval_s: 0`, `--windows 6` |

Voir le trafic MQTT : client **MQTTX** sur `localhost:1883`, topic `#`, ou
`docker exec -it chirpstack-docker-mosquitto-1 mosquitto_sub -t "#" -v`.

---

## Références
- Case Western Reserve University — Bearing Data Center
- ChirpStack v4 — https://www.chirpstack.io/docs
- LoRa Alliance — LoRaWAN 1.0.3 Specification, RP002-1.0.3 Regional Parameters
- IETF RFC 4493 — The AES-CMAC Algorithm