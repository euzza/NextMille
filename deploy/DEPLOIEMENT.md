# Déployer Nextmille sur le serveur Contabo, via GitHub, sans toucher aux autres projets

- Serveur : **77.216.195.210**
- Adresse finale : **https://nextmille.77-216-195-210.sslip.io** (gratuit, pointe tout seul vers l'IP du serveur)
- Dépôt GitHub : **NextMille** (privé)

## Règle d'or : tout ce qui est à Nextmille porte son propre nom

| Élément | Nextmille utilise | Les autres projets |
|---|---|---|
| Utilisateur Linux | `nextmille` | intacts |
| Dossiers | `/opt/nextmille`, `/var/lib/nextmille`, `/var/log/nextmille`, `/etc/nextmille`, `/var/backups/nextmille` | intacts |
| Base PostgreSQL | rôle `nextmille`, base `nextmille` | intactes |
| Ports Odoo (internes, non publics) | `8169` et `8172` | intacts |
| Service | `nextmille-odoo` | intacts |
| Serveur web (Caddy, déjà utilisé par l'autre projet) | un **nouveau** fichier `/etc/caddy/nextmille.caddy` + **une ligne** `import` ajoutée à la fin du Caddyfile | leurs blocs ne sont pas modifiés |
| Adresse | `nextmille.77-216-195-210.sslip.io` | l'autre projet garde `77-216-195-210.sslip.io` |

⛔ **À NE JAMAIS FAIRE sur ce serveur** : réinstaller le VPS, `apt upgrade`, `ufw enable`,
installer **nginx** ou **apache** (Caddy tient déjà les ports 80/443), modifier les blocs existants du Caddyfile,
`systemctl stop caddy` / `restart caddy` (utilisez seulement `reload`), `systemctl restart postgresql`.

⚠️ **La base de données ne va JAMAIS sur GitHub** (elle contient les noms et paiements des chauffeurs).
Elle est envoyée directement au serveur avec `scp` (étape 5).

---

## PARTIE 1 : sur votre ordinateur

### Étape 1 : Créer le dépôt sur GitHub

1. Sur https://github.com/new : *Repository name* = `NextMille`, cochez **Private**.
   Ne cochez **rien** d'autre (pas de README, pas de .gitignore).
2. Cliquez sur **Create repository**.

### Étape 2 : Envoyer le projet sur GitHub

Remplacez `VOTRE_COMPTE` par votre nom d'utilisateur GitHub.

```bash
cd ~/Desktop/projet1
git init -b main
git add .
git status                      # VÉRIFIER : odoo.conf, .vscode, .idea ne doivent PAS apparaître
git commit -m "Nextmille: modules Odoo + fichiers de déploiement"
git remote add origin git@github.com:VOTRE_COMPTE/NextMille.git
git push -u origin main
```

Si `git push` refuse (« Permission denied (publickey) ») : ajoutez votre clé à GitHub
(*Settings → SSH and GPG keys → New SSH key*), en collant le résultat de :
```bash
cat ~/.ssh/id_ed25519.pub
```

### Étape 3 : Sauvegarder la base (le jour du déploiement)

```bash
D=~/nextmille_backups/$(date +%Y-%m-%d_%H%M); mkdir -p "$D"
pg_dump -Fc -d nextmille -f "$D/nextmille.dump"
tar -czf "$D/filestore.tar.gz" -C ~/.local/share/Odoo/filestore nextmille
ls -lh "$D"
```

👉 **À partir de maintenant, ne saisissez plus rien dans l'Odoo local.**

---

## PARTIE 2 : sur le serveur (`ssh root@77.216.195.210`)

### Étape 4 : Inspecter le serveur (lecture seule, ne change rien)

```bash
lsb_release -ds                            # version d'Ubuntu
python3 --version                          # Odoo 18 : Python 3.10, 3.11 ou 3.12
psql --version 2>/dev/null                 # version de PostgreSQL (votre ordinateur : 16)
free -h; df -h /                           # mémoire / disque libres (il faut ~1,5 Go RAM libre, ~5 Go disque)
ss -tlnp | grep -E ':(80|443|8169|8172|5432)\b'   # qui utilise les ports
systemctl is-active caddy postgresql 2>/dev/null   # Caddy installé directement ? (attendu : active)
cat /etc/caddy/Caddyfile 2>/dev/null       # configuration Caddy actuelle (l'autre projet)
docker ps --format '{{.Names}}  {{.Image}}  {{.Ports}}' 2>/dev/null   # Caddy dans Docker ?
ls /opt                                    # dossiers existants
```

**Continuez seulement si** :
- `python3 --version` donne 3.10, 3.11 ou 3.12 ;
- les ports **8169 et 8172 sont libres** (rien ne s'affiche pour eux) ;
- `systemctl is-active caddy` affiche **active** et `/etc/caddy/Caddyfile` existe
  (Caddy installé directement sur le serveur).
  ⛔ Si Caddy tourne **dans Docker** (il apparaît dans `docker ps`) ou si le Caddyfile est ailleurs :
  **arrêtez-vous** et envoyez le résultat de ces commandes : l'étape 10 doit être adaptée ;
- `/opt/nextmille` n'existe pas déjà ;
- `nextmille.77-216-195-210.sslip.io` n'apparaît **pas** dans le Caddyfile
  (l'autre projet utilise `77-216-195-210.sslip.io` : c'est normal).

**Si `psql --version` donne moins de 16** (par exemple 14 sur Ubuntu 22.04), la sauvegarde de
l'étape 3 ne pourra pas être restaurée telle quelle. Faites-la alors en SQL simple, sur votre ordinateur :
```bash
pg_dump -Fp --no-owner --no-privileges -d nextmille -f "$D/nextmille.sql"
```
et à l'étape 8, remplacez la ligne `pg_restore ...` par :
```bash
sudo -u nextmille psql -d nextmille -v ON_ERROR_STOP=0 -f /root/nextmille-import/nextmille.sql
```
(envoyez `nextmille.sql` à l'étape 5 à la place de `nextmille.dump`).

En cas de doute, envoyez le résultat de ces commandes avant de continuer.

### Étape 5 : Envoyer la sauvegarde au serveur (depuis VOTRE ORDINATEUR)

```bash
ssh root@77.216.195.210 "mkdir -p /root/nextmille-import && chmod 700 /root/nextmille-import"
scp "$D/nextmille.dump" "$D/filestore.tar.gz" root@77.216.195.210:/root/nextmille-import/
```

### Étape 6 : Installer (sur le serveur)

```bash
# Paquets manquants uniquement (apt install n'enlève et ne met à jour rien d'autre)
apt update
apt install -y git python3-venv python3-dev build-essential \
    libpq-dev libxml2-dev libxslt1-dev libldap2-dev libsasl2-dev libjpeg-dev zlib1g-dev \
    postgresql wkhtmltopdf fonts-dejavu-core

# Utilisateur dédié + rôle PostgreSQL dédié
adduser --system --group --home /opt/nextmille --shell /bin/bash nextmille
sudo -u postgres createuser --createdb nextmille

# Dossiers dédiés
mkdir -p /var/lib/nextmille /var/log/nextmille /var/backups/nextmille /etc/nextmille
chown nextmille:nextmille /var/lib/nextmille /var/log/nextmille /var/backups/nextmille
```

#### 6a. Cloner le dépôt NextMille (clé de déploiement en lecture seule)

```bash
sudo -u nextmille mkdir -p -m 700 /opt/nextmille/.ssh
sudo -u nextmille ssh-keygen -t ed25519 -N "" -f /opt/nextmille/.ssh/id_ed25519 -C "nextmille-deploy"
cat /opt/nextmille/.ssh/id_ed25519.pub
```
Copiez la ligne affichée → GitHub → dépôt **NextMille** → *Settings → Deploy keys → Add deploy key*
(titre : `serveur contabo`, **ne cochez pas** *Allow write access*). Puis :

```bash
sudo -u nextmille git clone git@github.com:VOTRE_COMPTE/NextMille.git /opt/nextmille/app
# (répondez "yes" à la question sur github.com)
```

#### 6b. Odoo 18, exactement la même version que votre ordinateur

```bash
sudo -u nextmille bash -c '
  mkdir /opt/nextmille/odoo && cd /opt/nextmille/odoo &&
  git init -q && git remote add origin https://github.com/odoo/odoo.git &&
  git fetch --depth 1 origin 39e512ffb63ae23852e64ca69e343310996d6bfe &&
  git checkout -q FETCH_HEAD &&
  python3 -m venv /opt/nextmille/venv &&
  /opt/nextmille/venv/bin/pip install --upgrade pip wheel &&
  /opt/nextmille/venv/bin/pip install -r /opt/nextmille/odoo/requirements.txt
'
```
(Le téléchargement et l'installation prennent 5 à 15 minutes.)

### Étape 7 : Configuration

```bash
cp /opt/nextmille/app/deploy/odoo.prod.conf.example /etc/nextmille/odoo.conf

# Générer le mot de passe maître : NOTEZ-LE dans un gestionnaire de mots de passe
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
nano /etc/nextmille/odoo.conf          # remplacer CHANGE_ME par ce mot de passe

chown nextmille:nextmille /etc/nextmille/odoo.conf && chmod 640 /etc/nextmille/odoo.conf
```

### Étape 8 : Restaurer VOS DONNÉES

```bash
sudo -u nextmille createdb nextmille
sudo -u nextmille pg_restore --no-owner --role=nextmille -d nextmille /root/nextmille-import/nextmille.dump

mkdir -p /var/lib/nextmille/filestore
tar -xzf /root/nextmille-import/filestore.tar.gz -C /var/lib/nextmille/filestore/
chown -R nextmille:nextmille /var/lib/nextmille

# Vérifier : doit afficher le même nombre que sur votre ordinateur
sudo -u nextmille psql -d nextmille -Atc "select 'chauffeurs', count(*) from gestion_driver union all select 'reglements', count(*) from gestion_settlement union all select 'lignes', count(*) from gestion_settlement_line"

# Adresse publique du site (utilisée dans les liens et les PDF)
sudo -u nextmille psql -d nextmille -c "UPDATE ir_config_parameter SET value='https://nextmille.77-216-195-210.sslip.io' WHERE key='web.base.url';"
sudo -u nextmille psql -d nextmille -c "INSERT INTO ir_config_parameter (key, value, create_date, write_date) VALUES ('web.base.url.freeze', 'True', now(), now()) ON CONFLICT (key) DO UPDATE SET value='True';"

# Mettre les modules à jour sur le serveur (ne touche pas aux données)
sudo -u nextmille /opt/nextmille/venv/bin/python3 /opt/nextmille/odoo/odoo-bin -c /etc/nextmille/odoo.conf \
    -u nextmille,nextmille_backend_theme --stop-after-init
```

### Étape 9 : Démarrer Odoo automatiquement

```bash
cp /opt/nextmille/app/deploy/nextmille-odoo.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now nextmille-odoo
systemctl status nextmille-odoo --no-pager        # doit afficher "active (running)"
curl -sI http://127.0.0.1:8169/web/login | head -1 # doit afficher "200 OK"
```

### Étape 10 : HTTPS avec Caddy (sans toucher à l'autre projet)

Caddy obtient et renouvelle **tout seul** le certificat HTTPS de la nouvelle adresse.

```bash
# 10a. Copie de sécurité de la configuration actuelle de Caddy
cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.avant-nextmille

# 10b. Le site Nextmille dans son propre fichier
cp /opt/nextmille/app/deploy/nextmille.caddy /etc/caddy/nextmille.caddy
chmod 644 /etc/caddy/nextmille.caddy

# 10c. UNE ligne ajoutée à la FIN du Caddyfile (le reste n'est pas modifié)
echo 'import /etc/caddy/nextmille.caddy' >> /etc/caddy/Caddyfile
tail -3 /etc/caddy/Caddyfile

# 10d. Vérifier AVANT d'appliquer
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
```

- Si la dernière ligne affiche **`Valid configuration`** :
  ```bash
  systemctl reload caddy        # "reload" : l'autre projet continue de tourner sans coupure
  ```
- Si elle affiche une **erreur** : **ne rechargez pas**, remettez l'ancienne configuration et envoyez-moi l'erreur :
  ```bash
  cp /etc/caddy/Caddyfile.avant-nextmille /etc/caddy/Caddyfile
  rm /etc/caddy/nextmille.caddy
  ```

Vérifier (le premier accès peut prendre 10 à 30 secondes, le temps que Caddy obtienne le certificat) :
```bash
curl -sI https://nextmille.77-216-195-210.sslip.io/web/login | head -1     # doit afficher 200
curl -sI https://77-216-195-210.sslip.io/ | head -1                          # l'autre projet : toujours 200
journalctl -u caddy -n 30 --no-pager | grep -i nextmille                     # en cas de souci de certificat
```

### Étape 11 : Sauvegardes automatiques chaque nuit

```bash
sudo -u nextmille /opt/nextmille/app/deploy/backup_nextmille.sh       # test : doit afficher "Backup OK"
(sudo -u nextmille crontab -l 2>/dev/null; echo "30 2 * * * /opt/nextmille/app/deploy/backup_nextmille.sh >> /var/log/nextmille/backup.log 2>&1") | sudo -u nextmille crontab -
```

Une fois par semaine, copiez-les aussi sur votre ordinateur :
```bash
rsync -av root@77.216.195.210:/var/backups/nextmille/ ~/nextmille_backups/serveur/
```

### Étape 12 : Vérifier et finir

1. Ouvrez **https://nextmille.77-216-195-210.sslip.io** → connexion → vos chauffeurs et règlements sont là.
2. Vérifiez que **les autres projets du serveur fonctionnent toujours**.
3. `https://nextmille.77-216-195-210.sslip.io/web/database/manager` doit afficher **404**.
4. Dans Odoo : changez le mot de passe **admin**, archivez l'utilisateur **demo**,
   donnez le groupe *Nextmille User / Manager* aux autres utilisateurs.
5. Supprimez la copie de transfert : `rm -rf /root/nextmille-import`
6. Téléphone : ouvrez la même adresse dans le navigateur, ou l'application **Odoo** avec cette adresse.

---

## Plus tard : mettre à jour le code (les données restent)

Sur votre ordinateur :
```bash
cd ~/Desktop/projet1 && git add . && git commit -m "Description du changement" && git push
```
Sur le serveur :
```bash
sudo -u nextmille /opt/nextmille/app/deploy/backup_nextmille.sh          # sauvegarde avant
sudo -u nextmille git -C /opt/nextmille/app pull
systemctl stop nextmille-odoo
sudo -u nextmille /opt/nextmille/venv/bin/python3 /opt/nextmille/odoo/odoo-bin -c /etc/nextmille/odoo.conf \
    -u nextmille,nextmille_backend_theme --stop-after-init
systemctl start nextmille-odoo
```

## En cas de problème

- Journaux Odoo : `tail -n 100 /var/log/nextmille/odoo.log`
- Journaux du service : `journalctl -u nextmille-odoo -n 100 --no-pager`
- Retirer complètement Nextmille sans toucher au reste :
  `systemctl disable --now nextmille-odoo`, puis remettre `/etc/caddy/Caddyfile.avant-nextmille`
  à la place de `/etc/caddy/Caddyfile` et `systemctl reload caddy`
