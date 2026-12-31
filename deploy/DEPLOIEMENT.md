# Déployer Nextmille avec Docker sur le serveur Contabo (sans perdre les données)

- Serveur : **77.216.195.210** (Ubuntu 24.04.5, 3,8 Go RAM + 2 Go swap)
- Adresse finale : **https://nextmille.77-216-195-210.sslip.io**
- Dépôt GitHub : **euzza/NextMille** (cloné dans `/opt/nextmille/app`)

Toute cette procédure a été **testée le 30/12/2026** sur une copie des vraies données
(8 chauffeurs, 42 règlements, 225 lignes, PDF, import, sécurité, sauvegarde, redémarrage).

## Organisation du serveur

| Projet | Comment il tourne | Adresse | Touché par Nextmille ? |
|---|---|---|---|
| **maree** | Docker (`/opt/maree`), son Caddy tient les ports 80/443 | https://77-216-195-210.sslip.io | **un fichier ajouté** (`compose.override.yaml`), rien de modifié |
| **Bloom Cake** | nginx | http://77.216.195.210:8080 | **non** |
| **Nextmille** | Docker (`/opt/nextmille/app/deploy/docker`) : conteneurs `nextmille-db-1` + `nextmille-odoo-1` | https://nextmille.77-216-195-210.sslip.io | – |

Nextmille **n'ouvre aucun port** sur le serveur : seul le Caddy de maree lui parle, par le réseau Docker.

⛔ **À NE JAMAIS FAIRE** : `docker compose down -v` (le `-v` **efface les données**),
modifier les fichiers de `/opt/maree`, `docker compose down` dans `/opt/maree`, `apt upgrade`, `ufw enable`.

⚠️ **La base de données ne va jamais sur GitHub.** Les secrets (`.env`, `odoo.conf`) non plus.

---

## Déjà fait ✅

1. Dépôt GitHub `euzza/NextMille` créé et code envoyé.
2. Sauvegarde vérifiée : `~/nextmille_backups/2026-12-30_1230/` (sur votre ordinateur).
3. Sauvegarde envoyée sur le serveur : `/root/nextmille-import/` (`nextmille.dump`, `filestore.tar.gz`).
4. Swap de 2 Go ajouté.
5. Projet cloné dans `/opt/nextmille/app`.

(Les paquets `apt` installés avant le passage à Docker ne servent plus ; ils ne gênent rien.
Pour libérer un peu de mémoire : `systemctl disable --now postgresql` — Nextmille a sa propre base dans Docker.)

---

## Étape A : Récupérer la version Docker du projet (serveur)

```bash
git -C /opt/nextmille/app pull
ls /opt/nextmille/app/deploy/docker        # doit afficher : compose.yaml  odoo.conf.example
```

## Étape B : Créer les secrets (serveur)

```bash
cd /opt/nextmille/app/deploy/docker

# Mot de passe de la base (personne n'a besoin de le connaître)
printf "DB_PASSWORD=%s\nPROXY_NETWORK=maree_interne\n" "$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')" > .env
chmod 600 .env

# Mot de passe maître d'Odoo : NOTEZ-LE dans un gestionnaire de mots de passe
# (ne copiez JAMAIS cette ligne affichée dans un message, un chat ou un e-mail)
MAITRE=$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))'); echo "Mot de passe maître : $MAITRE"
sed "s/^admin_passwd = CHANGE_ME/admin_passwd = $MAITRE/" odoo.conf.example > odoo.conf
chown 100:101 odoo.conf && chmod 640 odoo.conf      # lisible seulement par Odoo dans le conteneur
grep -c "^admin_passwd = CHANGE_ME" odoo.conf; grep -c "^DB_PASSWORD=CHANGE_ME" .env   # doivent afficher 0 et 0
```

## Étape C : Démarrer la base et restaurer VOS DONNÉES (serveur)

```bash
cd /opt/nextmille/app/deploy/docker
docker compose up -d db
sleep 15 && docker compose ps                        # db doit être "healthy"

# Base de données
docker compose exec -T db createdb -U odoo nextmille
docker compose exec -T db pg_restore -U odoo --no-owner --role=odoo -d nextmille < /root/nextmille-import/nextmille.dump

# Fichiers joints (logos, PDF...)
docker compose run --rm --no-deps --user root -v /root/nextmille-import:/import:ro --entrypoint bash odoo \
  -c "mkdir -p /var/lib/odoo/filestore && tar -xzf /import/filestore.tar.gz -C /var/lib/odoo/filestore && chown -R odoo:odoo /var/lib/odoo"

# Vérification : 8 chauffeurs, 42 règlements, 225 lignes
docker compose exec -T db psql -U odoo -d nextmille -Atc "select 'chauffeurs', count(*) from gestion_driver union all select 'reglements', count(*) from gestion_settlement union all select 'lignes', count(*) from gestion_settlement_line"

# Adresse publique du site + génération des PDF depuis l'intérieur du conteneur
docker compose exec -T db psql -U odoo -d nextmille \
  -c "UPDATE ir_config_parameter SET value='https://nextmille.77-216-195-210.sslip.io' WHERE key='web.base.url';" \
  -c "INSERT INTO ir_config_parameter (key, value, create_date, write_date) VALUES ('web.base.url.freeze', 'True', now(), now()) ON CONFLICT (key) DO UPDATE SET value='True';" \
  -c "INSERT INTO ir_config_parameter (key, value, create_date, write_date) VALUES ('report.url', 'http://localhost:8069', now(), now()) ON CONFLICT (key) DO UPDATE SET value='http://localhost:8069';"

# Mettre les modules à jour pour cette version d'Odoo (ne touche pas aux données)
docker compose run --rm odoo odoo -u nextmille,nextmille_backend_theme --stop-after-init

# Démarrer Odoo
docker compose up -d
sleep 20 && docker compose ps                        # db "healthy", odoo "Up"
```

Vérifier que le Caddy de maree voit bien Odoo (rien n'est encore publié) :
```bash
docker exec maree-web-1 wget -q -O /dev/null -S http://nextmille-odoo:8069/web/login 2>&1 | grep "HTTP/"   # doit afficher 200
```

## Étape D : Publier en HTTPS par le Caddy de maree (à une heure calme)

maree garde **sa configuration inchangée** ; seul effet : **quelques secondes de coupure** de maree
pendant que son conteneur Caddy redémarre. Bloom Cake n'est pas concerné.

```bash
cd /opt/maree
cp /opt/nextmille/app/deploy/maree-compose.override.yaml /opt/maree/compose.override.yaml
echo "compose.override.yaml" >> /opt/maree/.git/info/exclude

# VÉRIFIER avant d'appliquer (ne coupe rien)
docker compose run --rm --no-deps web caddy validate --config /etc/caddy/avec-nextmille.Caddyfile --adapter caddyfile
```

- Si la fin affiche **`Valid configuration`** :
  ```bash
  docker compose up -d --no-deps web
  docker compose ps                    # maree-web-1 et maree-maree-1 "Up"
  ```
- Si **erreur** : n'appliquez pas, `rm /opt/maree/compose.override.yaml`, et envoyez l'erreur.

Vérifier les 3 projets (attendre 10 à 30 s pour le certificat de Nextmille) :
```bash
curl -sI https://77-216-195-210.sslip.io/ | head -1                         # maree : 200
curl -sI https://nextmille.77-216-195-210.sslip.io/web/login | head -1    # Nextmille : 200
curl -sI http://77.216.195.210:8080/ | head -1                              # Bloom Cake : 200
curl -sI https://nextmille.77-216-195-210.sslip.io/web/database/manager | head -1   # doit être 404
```

**Retour en arrière** (maree exactement comme avant) :
`cd /opt/maree && rm compose.override.yaml && docker compose up -d --no-deps web`

## Étape E : Sauvegardes automatiques chaque nuit (serveur)

```bash
mkdir -p /var/backups/nextmille && chmod 700 /var/backups/nextmille
/opt/nextmille/app/deploy/backup_nextmille.sh            # test : doit afficher "Backup OK"
(crontab -l 2>/dev/null; echo "30 2 * * * /opt/nextmille/app/deploy/backup_nextmille.sh >> /var/log/nextmille-backup.log 2>&1") | crontab -
```

Une fois par semaine, sur votre ordinateur :
```bash
rsync -av root@77.216.195.210:/var/backups/nextmille/ ~/nextmille_backups/serveur/
```

## Étape F : Finir

1. Ouvrez **https://nextmille.77-216-195-210.sslip.io**, connectez-vous : vos données sont là.
2. Imprimez un règlement (bouton *Print Settlement*) pour vérifier le PDF.
3. Changez le mot de passe **admin**, archivez l'utilisateur **demo**, donnez le groupe
   *Nextmille User / Manager* aux autres utilisateurs.
4. Supprimez la copie de transfert : `rm -rf /root/nextmille-import`
5. Téléphone : même adresse dans le navigateur, ou application **Odoo**.

---

## Plus tard : mettre à jour le code (les données restent)

Sur votre ordinateur : `cd ~/Desktop/projet1 && git add . && git commit -m "Mon changement" && git push`

Sur le serveur (une seule fois, car le dossier appartient à l'utilisateur `nextmille`) :
`git config --global --add safe.directory /opt/nextmille/app`

Puis à chaque mise à jour :
```bash
/opt/nextmille/app/deploy/backup_nextmille.sh                     # sauvegarde avant
git -C /opt/nextmille/app pull
cd /opt/nextmille/app/deploy/docker
docker compose run --rm odoo odoo -u nextmille,nextmille_backend_theme --stop-after-init
docker compose up -d && docker compose restart odoo
```
Si `deploy/nextmille.caddy` a changé :
`cd /opt/maree && docker compose exec web caddy reload --config /etc/caddy/avec-nextmille.Caddyfile --adapter caddyfile`

## En cas de problème

- Journaux Odoo : `cd /opt/nextmille/app/deploy/docker && docker compose logs --tail 100 odoo`
- Journaux du Caddy de maree : `docker logs --tail 50 maree-web-1`
- Restaurer une sauvegarde : refaire l'étape C avec un dossier de `/var/backups/nextmille/`
  (avant : `docker compose stop odoo` et `docker compose exec -T db dropdb -U odoo nextmille`).
- Arrêter Nextmille sans rien perdre : `cd /opt/nextmille/app/deploy/docker && docker compose stop`
