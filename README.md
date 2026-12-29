# Embudo

PWA personal: pegas un enlace y guardas el video en el iPhone.

## Desplegar en Vercel
1. En Vercel: Add New > Project > importa este repositorio.
2. En Environment Variables agrega `CLAVE` con una contraseña larga (mínimo 8 caracteres). Sin ella la app no abre.
3. Deploy. Abre la dirección en Safari y toca Compartir > Agregar a inicio.

## Atajo del iPhone: guarda directo en Fotos
En la app Atajos, crea uno nuevo con estas acciones:
1. **Obtener portapapeles**
2. **Obtener contenido de URL**: `https://TU-APP.vercel.app/api/bajar`
   - Método: POST
   - Cabeceras: `Authorization` = `Bearer TU_CLAVE`
   - Cuerpo de la solicitud: JSON, con un campo de texto `url` = Portapapeles
3. **Guardar en el álbum de fotos**

No compartas el atajo: lleva tu clave adentro.

## Límites
- 200 MB por video y unos 4 minutos de proceso por descarga.
- No baja videos privados ni con DRM.
- Un sitio puede bloquear a los servidores de Vercel. El motivo sale en Vercel > Logs.

## Mantenimiento
Si un sitio deja de funcionar: Deployments > Redeploy, sin usar el caché. Instala la última versión de yt-dlp.

## Cookies (opcional)
Si un sitio exige sesión, la variable `COOKIES` acepta un cookies.txt en formato Netscape.
Da acceso a esa cuenta: nunca la subas al repositorio. El sitio también podría limitar la cuenta.

Descarga solo videos tuyos o que tengas permiso de guardar.
