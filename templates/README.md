# Templates

`index.html` : unique template Jinja2 servi par Flask. Coquille minimale (head, meta,
favicon), injection dans `window` des données serveur consommées par le front Vue
(`HELP_LINKS`, `APP_INFO`, `ENV_NAME`), point de montage `<div id="app">` et chargement
du bundle Vite. Toute l'interface est rendue en Vue dans `front/`.
