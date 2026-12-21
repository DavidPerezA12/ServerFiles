# Perfil del Mac mini

Referencia revisada el 27 de octubre de 2026: Mac mini M1 (`Macmini9,1`),
Apple Silicon, macOS 15.7.5. Describe la instalación existente y qué conservar;
no ordena instalar el catálogo completo de dotfiles. Las cuentas, credenciales
y direcciones privadas se mantienen fuera del repo.

## Herramientas y apps

- `dotfiles/Brewfile.mini` recoge las herramientas y apps compartidas que
  Homebrew ya gestiona, sin enumerar dependencias transitivas.
- El `Brewfile` de Serverfiles recoge Netdata, macmon, smartmontools y
  `python@3.14`. El panel usa `/opt/homebrew/bin/python3`.
- Node está instalado con Homebrew. Android tiene JDK 17, command-line
  tools, platform-tools y el ejecutable del emulador. Xcode completo está
  instalado y seleccionado. Esto no acredita builds ni imágenes de emulador.
- Claude Code, Codex y OpenCode están disponibles fuera del inventario de
  fórmulas/casks correspondiente. OpenCode usa `~/.opencode/bin/opencode`.
  No deben instalarse otra vez para satisfacer el Brewfile general.
- MesloLGS NF está instalada en las fuentes del usuario e iTerm2 la usa.
  No hace falta instalar otro cask para corregir un aviso de inventario.
- Las apps presentes fuera del inventario de casks son: Amphetamine,
  ChatGPT, Claude, CleanMyMac X, Godot, Google Chrome, Google Drive,
  Jump Desktop, Jump Desktop Connect, Magnet, Parallels Desktop, Tailscale,
  Telegram, Visual Studio Code, Xcode y Logi Options+.
  Su presencia no acredita que estén iniciadas sus sesiones.
- AlDente y Wispr Flow están excluidas del mini y no están instaladas.

Las herramientas adicionales del catálogo general, bases de datos locales,
contenedores, agentes y apps opcionales requieren una elección antes de
añadirlas; su ausencia no es un fallo de este perfil. Las versiones de SDK
e imágenes se eligen según el proyecto, sin publicar datos de sus proyectos.

## Configuración compartida y local

| Elemento | Estado de referencia |
|---|---|
| Zsh, Powerlevel10k y Neovim | Enlaces al checkout de dotfiles; sintaxis, prompt y ruta de Neovim comprobados |
| iTerm2 | Lee las preferencias de `dotfiles/config/iterm2` |
| Git | `~/.gitconfig` es un archivo local con identidad; no existe `~/.gitconfig.local` ni el enlace `~/.gitignore_global` |
| SSH | Remote Login activo; `~/.ssh/config` es válido y todavía no incluye la configuración compartida de dotfiles |

Los dos últimos son diferencias conocidas respecto al instalador completo,
no permiso para sobrescribir archivos. `dotfiles/install.sh --verify` se
detiene en el enlace de Git ausente. Adoptar esa parte del instalador es un
cambio separado: conservar primero toda la configuración local y trasladar
la identidad a `~/.gitconfig.local`, sin publicarla. La configuración SSH
existente también debe conservarse si se acuerda añadir el `Include`.

## Panel y acceso remoto

- Hay un único panel, con el LaunchAgent existente
  `local.david.netdata-dashboard`. No está instalado `local.serverfiles.panel`.
  Ambos nombres están soportados en [MONITORING.md](MONITORING.md); se conserva
  el agente que funciona sin migrarlo para igualar un nombre de plantilla.
- Ejecuta la copia de `server.py` en
  `~/Library/Application Support/PanelMacMini`. `server.py`, `index.html` y
  `mac-sensors.m` coinciden con los del repo. `mac-sensors` está compilado
  para arm64 y devuelve lecturas. Una actualización del repo no sustituye
  esta copia ni reinicia el servicio.
- Netdata y el panel responden localmente en sus puertos 19999 y 20000.
  La ruta del panel es `/mini/`. Serve conserva ambas rutas de monitorización
  en HTTPS 19999, privadas para el tailnet. Existen otras rutas que este
  perfil no debe reemplazar.
- Tailscale informa `BackendState: Running`, sin avisos de salud. Las CLI
  de la app y de Homebrew consultan el mismo nodo.
- T3 Code funciona como servicio `com.t3tools.t3code.service`, sin la app de
  escritorio, que está desinstalada en este mini. El registro del servicio
  indica que T3 Connect es accesible; el acceso desde un cliente sigue siendo
  una prueba aparte.
- Jump Desktop Connect tiene daemon y agente activos, con permisos de
  Accesibilidad y Grabación de pantalla concedidos. El control desde un
  cliente sigue siendo una prueba aparte.
- VS Code Tunnels está instalado como servicio y comunica `Connected`.
  Abrir un proyecto desde el cliente sigue siendo una prueba aparte.
- CLIProxyAPI (16/12/2026, traído del MacBook): `brew services` con
  `sh.brew.cliproxyapi`, en `127.0.0.1:8317`, publicado con Serve en HTTPS
  8317 solo para el tailnet. Usa el panel propio (`mis-cambios`) en
  `/opt/homebrew/etc/static/management.html`; su código está en el propio mini
  (`~/Developer/Cli-Proxy-API-Management-Center`) desde el 21/12/2026. Detalle en
  [MINI.md](MINI.md).

## Inicio y energía

El inicio de sesión automático está configurado para la cuenta local;
FileVault está desactivado. `sleep=0`, `autorestart=1` y `womp=1`.
Los login items existentes son Raycast, Google Drive, Macs Fan Control,
Magnet y Amphetamine, sin rutas rotas.

Esto describe los ajustes y procesos comprobados, no demuestra recuperación
tras un corte de luz ni confirma los ajustes internos de Amphetamine.

## Comprobar el perfil sin aplicar cambios

Desde cada checkout:

```sh
# dotfiles
make brew-check-mini

# Serverfiles
brew bundle check --no-upgrade --file Brewfile
./scripts/verify.sh
```

Las comprobaciones no instalan nada. Los accesos desde MacBook/iPad y la
recuperación tras reiniciar se prueban por separado según
[CONNECTIONS.md](CONNECTIONS.md) y [MINI.md](MINI.md).
