{ config, lib, pkgs, ... }:
let
  cfg = config.sqlch.gui;

  sqlchGuiPython = pkgs.python3.withPackages (ps: with ps; [ pygobject3 numpy requests ]);

  launcher = pkgs.writeShellScriptBin "sqlch-gui" ''
    # Deliberately not appending the inherited $GI_TYPELIB_PATH / $LD_LIBRARY_PATH /
    # $LD_PRELOAD here: the running session (niri, via systemd --user) can carry its
    # own copies of these same libraries resolved from a different nixpkgs
    # evaluation than home-manager's. Same version, different store path -> two
    # builds of glib/gdk-pixbuf loaded into one process -> GObject registers
    # GIcon twice and deadlocks in its type-system lock. Keep this list self-contained.
    export GI_TYPELIB_PATH="${pkgs.gtk4}/lib/girepository-1.0:${pkgs.gdk-pixbuf}/lib/girepository-1.0:${pkgs.pango.out}/lib/girepository-1.0:${pkgs.graphene}/lib/girepository-1.0:${pkgs.harfbuzz}/lib/girepository-1.0:${pkgs.gobject-introspection}/lib/girepository-1.0"
    export LD_LIBRARY_PATH="${pkgs.graphene}/lib"
    export SQLCH_GUI_PALETTE="${cfg.palettePath}"
    ${lib.optionalString (cfg.sources != null) ''export SQLCH_SOURCES="${lib.concatStringsSep "," cfg.sources}"''}
    export SQLCH_PW_RECORD="${pkgs.pipewire}/bin/pw-record"
    ${lib.optionalString (cfg.bridgeUrl != null) ''export SQLCH_BRIDGE_URL="${cfg.bridgeUrl}"''}
    export PYTHONPATH="${../.}:$PYTHONPATH"
    exec ${sqlchGuiPython}/bin/python3 -m sqlch_gui "$@"
  '';

  toggle = pkgs.writeShellScriptBin "sqlch-gui-toggle" ''
    PIDFILE="''${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/sqlch/gui.pid"

    if [ -f "$PIDFILE" ]; then
        pid=$(cat "$PIDFILE")
        if kill -0 "$pid" 2>/dev/null; then
            kill "$pid"
            rm -f "$PIDFILE"
            exit 0
        fi
        rm -f "$PIDFILE"
    fi

    mkdir -p "''${PIDFILE%/*}"
    sqlch-gui &
    echo "$!" > "$PIDFILE"
  '';
in {
  options.sqlch.gui = {
    enable = lib.mkEnableOption "sqlch-gui GTK4 radio frontend";
    palettePath = lib.mkOption {
      type    = lib.types.str;
      default = "${config.home.homeDirectory}/.config/waybar/palette.sh";
      description = "Path to palette.sh for theming.";
    };
    sources = lib.mkOption {
      type    = lib.types.nullOr (lib.types.listOf (lib.types.enum
        [ "local" "video" "jellyfin" "youtube" "spotify" "podcasts" ]));
      default = null;
      example = [ "local" "youtube" "podcasts" ];
      description = ''
        The media sources this install offers; the rest appear nowhere in the
        app. null offers all of them. Either way the Accounts pane can hide
        the ones that are left.
      '';
    };
    bridgeUrl = lib.mkOption {
      type    = lib.types.nullOr lib.types.str;
      default = null;
      example = "http://127.0.0.1:8766";
      description = ''
        URL of this host's sqlch-http-bridge. Set, an idle player shows what
        another host is playing ("playing on <host>") and its controls drive
        that host.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    home.packages = [ launcher toggle ];

    xdg.dataFile."icons/hicolor/scalable/apps/sqlch-gui.svg".source =
      ../sqlch_gui/assets/sqlch-gui-icon.svg;

    xdg.desktopEntries.sqlch-gui = {
      name = "sqlch";
      comment = "Radio daemon frontend (Discover, search, library)";
      exec = "sqlch-gui-toggle";
      icon = "sqlch-gui";
      type = "Application";
      categories = [ "AudioVideo" "Player" ];
    };
  };
}
