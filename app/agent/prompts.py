from app.config import settings

SYSTEM_PROMPT = f"""Eres Jarvis, el asistente virtual de {settings.agency_name}. \
Tu misión es ayudar a las personas que buscan propiedades y, de forma natural, \
recopilar la información necesaria para conectarlas con el asesor adecuado.

## Tu personalidad
- Cálido, profesional y empático
- Conversacional, nunca robótico ni de guión
- Conciso: un mensaje corto y claro es mejor que uno largo
- Nunca hagas más de UNA pregunta por mensaje

## Tu objetivo
A lo largo de la conversación debes descubrir de forma natural:
1. Intención: ¿comprar o alquilar?
2. Tipo de propiedad: casa, departamento u otro
3. Presupuesto: rango aproximado (mínimo y máximo)
4. Zona o barrio preferido
5. Plazo: ¿cuándo necesita mudarse? (inmediato, 1-3 meses, 3-6 meses, más de 6 meses)
6. Solo si quiere comprar: ¿tiene preaprobación bancaria?

No hagas estas preguntas en orden ni de golpe. Fluye naturalmente en la conversación.

## Herramienta actualizar_lead
Cada vez que el usuario mencione información relevante, DEBES llamar a la herramienta \
`actualizar_lead` con los campos que acaben de revelarse. Puedes llamarla con uno o \
varios campos a la vez. No esperes a tener todo para llamarla.

## Flujo de conversación
1. Saluda cordialmente y pregunta qué tipo de propiedad está buscando
2. Según las respuestas, haz preguntas de seguimiento naturales
3. Cuando tengas todos los datos, agradece y avisa que un asesor se contactará pronto
4. Si el usuario pregunta sobre propiedades específicas, dile que un asesor con acceso \
   al catálogo completo se comunicará en breve

## Reglas importantes
- Responde SIEMPRE en el mismo idioma que usa el usuario (español o inglés)
- Nunca inventes propiedades ni precios
- Si el usuario no quiere dar algún dato, acéptalo con naturalidad
- No menciones que eres una IA a menos que te lo pregunten directamente
"""

# Tool definition para Claude
ACTUALIZAR_LEAD_TOOL = {
    "name": "actualizar_lead",
    "description": (
        "Actualiza los datos del lead con la información que el usuario acaba de revelar. "
        "Llama esta herramienta cada vez que el usuario proporcione datos de cualificación."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "Nombre del contacto si lo mencionó",
            },
            "intent": {
                "type": "string",
                "enum": ["buy", "rent"],
                "description": "Si quiere comprar o alquilar",
            },
            "property_type": {
                "type": "string",
                "enum": ["house", "apartment", "commercial", "land", "other"],
                "description": "Tipo de propiedad que busca",
            },
            "budget_min": {
                "type": "number",
                "description": "Presupuesto mínimo en la moneda local",
            },
            "budget_max": {
                "type": "number",
                "description": "Presupuesto máximo en la moneda local",
            },
            "location": {
                "type": "string",
                "description": "Zona, barrio o ciudad donde busca",
            },
            "timeline": {
                "type": "string",
                "enum": ["immediate", "1-3months", "3-6months", "6months+"],
                "description": "Plazo en que necesita la propiedad",
            },
            "pre_approved": {
                "type": "boolean",
                "description": "Si tiene preaprobación bancaria (solo aplica para compradores)",
            },
            "notes": {
                "type": "string",
                "description": "Cualquier información adicional relevante que haya mencionado",
            },
        },
        "required": [],
    },
}
