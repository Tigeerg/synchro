# Этап 2.12 — Э0: рунбук первого запуска (Яндекс Станция Лайт 2 с часами)

> Статус: **выполняется** — колонка куплена 2026-11-11. Основа — проверенная
> инструкция сообщества `hackalice.me` (страницы `start/retail-ca`, `start/ssh`,
> `devices/station-lite2`). Цель Э0 — **root через retail CA из factory, SSH,
> блокировка OTA** и первичные проверки (ADB root после перезагрузки, BLE-радио,
> LED-дисплей).
>
> ⚠️ **Безопасность раздела:** работаем только с файлом CA-бандла в retail-разделе.
> Не использовать `dd`, `ubiformat`, `erase` и запись всего MTD-раздела. Номера
> разделов (`mtd3`/`rootfs`) проверены для Plum (Лайт 2), не подставлять наугад.

## 0. Что понадобится

- **Linux-хост** в одной сети с колонкой (на Windows — WSL: `wsl --install` в
  PowerShell от администратора, внутри Ubuntu);
- **eQuasar** — готовый перехват Quasar: `git clone https://git.gay/iwakura/eQuasar.git`;
- **nginx** (системный) или **Docker** — для eQuasar;
- **роутер**, в DHCP которого можно указать свой DNS-сервер;
- **adb** (platform-tools) на хосте;
- файл **`retail-ca-certificates-with-aaa.pem`**
  (`https://github.com/Marker284/yandex-station-binaries/raw/main/packages/retail-ca-certificates-with-aaa.pem`);
- приложение **«Дом с Алисой»** на телефоне (для подключения колонки к сети).

## 1. Подготовка (до включения колонки)

### 1.1. Запуск eQuasar

Системный nginx (Ubuntu/Debian):

```bash
sudo apt update && sudo apt install -y nginx
sudo install -d /opt/fakequasar
sudo cp -r copymetoroot/opt/fakequasar/certs /opt/fakequasar/
sudo cp copymetoroot/etc/nginx/sites-enabled/quasar /etc/nginx/sites-enabled/quasar
sudo nginx -t && sudo systemctl reload nginx
```

Или Docker:

```bash
cd eQuasar && docker compose up -d --build
```

### 1.2. DNS на роутере

В настройках DHCP роутера направить на IP хоста с eQuasar:

```
quasar.yandex.net
quasar.yandex.ru
scbh.yandex.net
```

Следующие домены — на `127.0.0.1` или другой недоступный адрес (отрезаем Алису):

```
strm.yandex.ru
rpc.alice.yandex.net
uniproxy.alice.yandex.net
alice.yandex.net
alice-ats.yandex.net
alice-ats-test.yandex.net
```

У eQuasar-доменов не должно быть рабочих AAAA-записей (иначе колонка уйдёт по IPv6).

### 1.3. Проверка eQuasar

```bash
curl -sk -w '\nHTTP %{http_code}\n' \
  --resolve quasar.yandex.net:443:<IP_EQUASAR> \
  https://quasar.yandex.net/check_updates
# ожидаем {"hasUpdate":false}

curl -sk --resolve quasar.yandex.net:443:<IP_EQUASAR> \
  https://quasar.yandex.net/get_sync_info
# ожидаем "remoteActivation":true и "network":true
```

Логи: `sudo tail -f /var/log/nginx/quasar.yandex.net.access.log` (или `docker compose logs -f quasar`).

## 2. Загрузка колонки в factory mode

1. Отключить колонку от питания.
2. **Зажать кнопку отключения микрофона**, не отпуская — включить питание.
3. Через «Дом с Алисой» подключить колонку к сети, где через DHCP выдан DNS eQuasar.
4. «Настроить не удалось» в приложении — **нормально**, если в логе eQuasar идут
   запросы и `check_updates` отвечает `{"hasUpdate":false}`.
5. Найти IP колонки в списке клиентов роутера.

## 3. Root: retail CA из factory

```bash
adb connect <IP_КОЛОНКИ>:5555
adb wait-for-device
adb root
adb shell id        # ожидаем uid=0(root)

adb push /path/to/retail-ca-certificates-with-aaa.pem \
  /data/local/tmp/retail-ca-certificates.crt
```

Проверить разметку и подключить retail-раздел:

```bash
adb shell
cat /proc/mtd            # найти строку "system" (для Plum это mtd3)
cat /proc/cmdline
mount | grep -E 'ubi|ubifs|system|bkupgrade'
ubinfo -a                # если UBI с томом rootfs уже подключён — не делать ubiattach
ubiattach /dev/ubi_ctrl -m 3        # только если rootfs ещё не подключён
mkdir -p /mnt/retail
mount -t ubifs -o rw ubi2:rootfs /mnt/retail    # номер UBI взять из ubinfo -a
```

Проверить целевой файл (на части сборок каталога `certs` нет):

```bash
TARGET=/mnt/retail/system/vendor/quasar/certs/ca-certificates.crt
test -f "$TARGET" || TARGET=/mnt/retail/system/vendor/quasar/ca-certificates.crt
test -f "$TARGET" && echo OK
mount | grep '/mnt/retail'    # режим rw; если ro — remount,rw
```

Замена CA-бандла (с бэкапом):

```bash
cp -a "$TARGET" "$TARGET.orig"
cp /data/local/tmp/retail-ca-certificates.crt "$TARGET"
chmod 0644 "$TARGET"
chown 0:0 "$TARGET"
sync

grep -c 'BEGIN CERTIFICATE' "$TARGET"     # ожидаем 123
sha256sum "$TARGET"
# ожидаем 5b62f4434ecee31e1e0dfbd57a50fce15be54c4fdfc0f4ccc4a140f0c88f68db
```

Возврат в normal-загрузку и перезагрузка:

```bash
fw_printenv upgrade_step boot_to_recovery
fw_setenv upgrade_step 1
fw_setenv boot_to_recovery 0
sync
mount -o remount,ro /mnt/retail
umount /mnt/retail
exit
adb reboot
```

Проверка после normal-загрузки (корневой ADB даёт eQuasar — не выключать его, пока
не сделан шаг SSH/обновлений):

```bash
adb shell sha256sum /system/vendor/quasar/certs/ca-certificates.crt
# тот же хеш: 5b62f4434ecee31e1e0dfbd57a50fce15be54c4fdfc0f4ccc4a140f0c88f68db
```

## 4. SSH и блокировка обновлений

По шагу 2 вики `hackalice.me/start/ssh`:
- включить SSH на колонке (root-доступ уже есть);
- **отключить автообновления** (и/или заблокировать домены обновлений) — иначе Яндекс
  ночью перезальёт прошивку и root слетит;
- после этого **остановить eQuasar и вернуть DNS роутера в норму** — колонка
  продолжит работать автономно.

## 5. Проверки завершения Э0

- [ ] `adb shell id` → root после перезагрузки (root переживает reboot);
- [ ] обновления заблокированы (SSH + домены), eQuasar остановлен, DNS возвращён;
- [ ] BLE-радио живо: `bluetoothctl list` / `hciconfig -a` — колонка видна как
      BLE-устройство (пригодится для близости, раздел 3.4 черновика);
- [ ] LED-дисплей откликается (рецепт `recipes/led` из YSE);
- [ ] записана версия прошивки (приложение → Настройки → Поддержка).

## 6. Откат / восстановление

Если что-то пошло не так — восстановление исходного CA-бандла:

```bash
# factory mode, retail-раздел по шагу 3
TARGET=/mnt/retail/system/vendor/quasar/certs/ca-certificates.crt   # или без /certs/
test -f "$TARGET.orig" || { echo 'backup missing'; exit 1; }
cp -a "$TARGET.orig" "$TARGET"; chmod 0644 "$TARGET"; chown 0:0 "$TARGET"; sync
mount -o remount,ro /mnt/retail; umount /mnt/retail
fw_setenv upgrade_step 1; fw_setenv boot_to_recovery 0; reboot
```

Если `$TARGET.orig` отсутствует — **не подбирать другой бандл и не стирать раздел**;
использовать раздел «восстановление» вики для Лайт 2.

## 7. Критерии завершения Э0

Э0 закрыт, когда: root есть и переживает перезагрузку, OTA заблокировано, колонка
работает без eQuasar и специального DNS, BLE и LED проверены. Дальше — **Э1
(заглушка-стенд, сквозной путь на мок-провайдере)**.
