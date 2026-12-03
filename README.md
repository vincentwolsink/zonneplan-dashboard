# Zonneplan dashboard

Een dashboard voor klanten van Zonneplan Energie met een P1-meter (Zonneplan Connect):

- stroom- en gasverbruik, kosten en gemiddelde prijzen per maand, voor de laatste 12 maanden, een kalenderjaar, een verbruiksjaar of alles
- je voorschotten en een schatting van de volgende jaarafrekening, met een voorgesteld maandbedrag om quitte te spelen
- lichte en donkere modus

Het dashboard gebruikt de onofficiële API van de Zonneplan-app, op dezelfde manier als
[home-assistant-zonneplan-one](https://github.com/fsaris/home-assistant-zonneplan-one).
Dit project is niet verbonden aan Zonneplan. De API kan zonder aankondiging veranderen.

![Screenshot van het dashboard met demodata](docs/screenshot.png)

*Screenshot met verzonnen demodata.*

## Draaien met Docker

Je hebt alleen [`compose.yaml`](compose.yaml) nodig. Die gebruikt de kant-en-klare image
`ghcr.io/vincentwolsink/zonneplan-dashboard` (voor amd64 en arm64, dus ook voor een Raspberry Pi):

```sh
docker compose up -d
```

Log eenmalig in met het e-mailadres van je Zonneplan-account. Zonneplan mailt je een code:

```sh
docker compose run --rm zonneplan login jij@example.com
docker compose run --rm zonneplan otp 123456
```

Open <http://localhost:8080>. Het dashboard verschijnt binnen een minuut na het inloggen en wordt elk uur ververst.

- Je inlogtoken en de opgeslagen gegevens staan in het Docker-volume `zonneplan-data`. De webserver toont alleen de
  dashboardpagina, nooit deze bestanden.
- De poort is gekoppeld aan `127.0.0.1`, dus alleen je eigen computer kan het dashboard openen. Wil je het openen voor je
  thuisnetwerk, verander de poort dan in `"8080:8080"` in `compose.yaml`. Het dashboard heeft zelf geen login, dus zet het
  niet open naar internet.
- Bijwerken naar de nieuwste versie: `docker compose pull && docker compose up -d`. Wil je liever een vaste versie, vervang
  `latest` in `compose.yaml` dan door een versienummer, bijvoorbeeld `1.0.0`.
- Zelf bouwen uit de broncode: clone deze repository en start met `docker compose up -d --build`.
- Instellingen (omgevingsvariabelen): `REFRESH_MINUTES` (standaard 60), `PORT` (standaard 8080), en `ZONNEPLAN_APP_VERSION`
  als de API ooit een nieuwere appversie vereist.

## Draaien zonder Docker

Vereist Python 3.10 of nieuwer. Om de vaste kosten uit je jaarafrekening te lezen is ook `pdftotext` (poppler) of macOS nodig.

```sh
python3 dashboard.py login jij@example.com
python3 dashboard.py otp 123456
python3 dashboard.py            # gegevens ophalen, dashboard.html maken en openen
python3 server.py               # of: tonen op http://localhost:8080 en elk uur verversen
```

Gegevens worden opgeslagen in `~/.config/zonneplan-dashboard/` (wijzig dit met `ZONNEPLAN_HOME`).

## Hoe de schatting van de jaarafrekening werkt

Stroom en gas worden één keer per jaar samen afgerekend, vanaf de startdatum van je eerste contract (bijvoorbeeld 15 aug – 15 aug).
Het dashboard haalt je voorschotfacturen op via de API en schat de kosten van het lopende verbruiksjaar:

- **Tot nu toe:** je werkelijke verbruikskosten plus de vaste kosten per dag.
- **Resterende maanden:** je verbruik in dezelfde maand vorig jaar. Voor stroom gelden de prijzen van vorig jaar, gecorrigeerd
  voor hoeveel de prijzen de afgelopen 3 maanden veranderd zijn. Voor gas geldt je gemiddelde prijs van de afgelopen 3 maanden.
  Vanaf 2027 wordt teruglevering alleen tegen de marktprijs gerekend, omdat de salderingsregeling stopt.
- **Vaste kosten:** vaste leveringskosten, netbeheerkosten en de vermindering energiebelasting. Deze worden gelezen uit de
  dagtarieven op je laatste jaarafrekening. Heb je die nog niet, dan worden gemiddelde tarieven gebruikt. Bekende
  tariefwijzigingen voor latere jaren worden meegenomen: de vermindering energiebelasting 2027, en de nettarieven 2027 van
  Liander. Je kunt alle bedragen op de pagina aanpassen. Met Docker worden je aanpassingen op de server bewaard
  (in het volume), zodat ze in elke browser gelden; zonder Docker in je browser.

Het voorgestelde voorschot is het bedrag dat nodig is om in de resterende maanden ongeveer op nul uit te komen, naar boven
afgerond op € 5.

Voor verbruiksgegevens is een P1-meter nodig die via Zonneplan Connect is gekoppeld. Accounts zonder gas krijgen een dashboard
met alleen stroom.
