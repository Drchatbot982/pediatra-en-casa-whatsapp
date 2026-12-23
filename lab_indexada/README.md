# Laboratorio V7 — NO INSTALAR EN PRODUCCIÓN
23/12/2026. Rama independiente para casos sintéticos. No modificar los 21 módulos ni los candados existentes.

- Se añade un revisor indexado independiente. El barrera_v7.py de la raíz, puerta_autorizacion.py y seguridad_salida.py se mantienen intactos.
- run.py reconstruye el maestro del repositorio sin importar app.py. Comprueba hashes del maestro completo y cuatro archivos base antes de cualquier solicitud. Se comprobó localmente que el maestro coincide byte a byte (UTF-8) con el registro de OpenAI del caso de prueba.
- Cuatro solicitudes como máximo por ejecución, modelo fijo gpt-6-luna, sin reintentos automáticos; se detiene ante fallo de API/modelo. Un lote se ejecutaría durante la compilación explícitamente aprobada, no en cada arranque.
- health.py sólo sirve una comprobación de salud; no acepta consultas, no usa Twilio, no invoca modelos, ni expone registros. No activar nuevo despliegue ni reconstrucción automática.
- El Blueprint propone una instancia gratuita, sin nuevas bases de datos, sin secretos en GitHub. Solicita a Render una referencia a la variable OPENAI_API_KEY existente, no su valor. Render y OpenAI pueden tener límites y consumos de sus cuotas; aprobar el plan sólo después de revisar esos límites.
- Las pruebas simuladas del lote son 4/4. Aún no se han hecho llamadas reales desde el laboratorio. La prueba de transcripción no comprueba el procesamiento físico de audio. Las referencias válidas no aseguran pertinencia clínica; revisar evidencia y añadir pruebas de urgencia, medicamentos y demás candados antes de considerar integración en Sandbox privado.
