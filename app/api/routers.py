from fastapi import APIRouter, Body, Header, HTTPException, status, Response

from . import GECResult, GECResult_v2, GECRequest
from app.services import grammar_service

gec_router = APIRouter()


def check_content_type(content_type: str):
    """The request body must be JSON: application/json, with optional parameters such as '; charset=utf-8'."""
    if content_type.split(";")[0].strip().lower() != "application/json":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY)


@gec_router.post('/', response_model=GECResult, description="Submit a GEC request and get correction spans. The "
                 "optional `correction_unit` of the request body chooses whether each sentence is corrected on its "
                 "own (`sentence`, the default) or consecutive sentences together (`segment`).")
async def grammar(body: GECRequest, response: Response, content_type: str = Header(..., include_in_schema=False)):
    check_content_type(content_type)
    result = await grammar_service.process_request(body.text, body.language, body.correction_unit)
    response.headers['Content-Disposition'] = 'attachment; filename="api.json"'
    return result

V2_DESCRIPTION = """Corrects the text and explains each correction.

The text is split into sentences. The response has an entry for each sentence, with the original and the corrected
sentence and its `changes`: the positions of each correction in both sentences, its error type and short and long
explanations in Estonian. A correct sentence has no changes.

The optional `correction_unit` of the request body chooses how the text is corrected: each sentence on its own
(`sentence`, default) or consecutive sentences together as text segments (`segment`). See the request body schema.

The request must have the header `Content-Type: application/json`.
"""

V2_ERRORS = {
    413: {"description": "A sentence is too long for the model."},
    422: {"description": "Invalid request: a missing or too long `text`, an unsupported `language` or a "
                         "`Content-Type` other than `application/json`."},
    502: {"description": "Error in the grammar model."},
    503: {"description": "The grammar model is not available."},
}

# the request of the GECResult_v2 response example
V2_REQUEST_EXAMPLES = {
    "two_sentences": {
        "summary": "A sentence with errors and a correct sentence",
        "value": {"language": "et", "text": "Ta ütles et ta tuleb homme koolis. Kõik on korras.",
                  "correction_unit": "sentence"},
    },
}


@gec_router.post('/v2', response_model=GECResult_v2, summary="Grammar correction with explanations",
                 description=V2_DESCRIPTION, responses=V2_ERRORS)
async def grammar_v2(response: Response, body: GECRequest = Body(..., openapi_examples=V2_REQUEST_EXAMPLES),
                     content_type: str = Header(..., include_in_schema=False)):
    check_content_type(content_type)
    result = await grammar_service.process_request_v2(body.text, body.language, body.correction_unit)
    response.headers['Content-Disposition'] = 'attachment; filename="api.json"'
    return result
