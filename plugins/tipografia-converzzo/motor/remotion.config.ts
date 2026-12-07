import { Config } from "@remotion/cli/config";

// Usa el Chrome que ya está instalado en el sistema (evita la descarga bloqueada de remotion.media).
Config.setBrowserExecutable(process.env.TIPOGRAFIA_CHROME || "/usr/bin/google-chrome");
