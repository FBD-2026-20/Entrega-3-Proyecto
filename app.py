from flask import Flask, jsonify, request
from pymongo import MongoClient
from getpass import getpass
import secrets
import hmac

app = Flask(__name__)

password = getpass("Contraseña MongoDB: ")

client = MongoClient(
    host="157.253.236.88",
    port=8087,
    username="ISIS2304D04202620",
    password=password,
    authSource="admin",
    serverSelectionTimeoutMS=10000
)

db = client["ISIS2304D04202620"]

API_KEY = getpass("API KEY actual de APEX: ")

@app.before_request
def autenticar():
    token = request.headers.get("X-API-Key", "")
    if not hmac.compare_digest(
        token.encode(), API_KEY.encode()
    ):
        return jsonify({"error": "No autorizado"}), 401

@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "estado": "ok",
        "resenas": db.resenas_pasajero_conductor.count_documents({}),
        "calificaciones": db.calificaciones.count_documents({})
    })


@app.route("/resenas/publicas", methods=["GET"])
def resenas_publicas():
    cedula = request.args.get("conductor", type=int)
    orden = request.args.get("orden", "fecha")

    filtro = {
        "estado": {"$in": ["publicada", "destacada"]}
    }

    if cedula is not None:
        filtro["conductor.cedula"] = cedula

    campo = "utilidad" if orden == "utilidad" else "fecha_creacion"

    documentos = db.resenas_pasajero_conductor.find(
        filtro
    ).sort([(campo, -1), ("_id", 1)])

    items = []

    for d in documentos:
        items.append({
            "id": str(d["_id"]),
            "cedula_conductor": d["conductor"]["cedula"],
            "conductor": d["conductor"]["nombre"] + " " +
                         d["conductor"]["apellido"],
            "pasajero": d["pasajero"]["nombre"] + " " +
                        d["pasajero"]["apellido"],
            "calificacion": d["calificacion"],
            "comentario": d["comentario"],
            "estado": d["estado"],
            "utilidad": d["utilidad"],
            "fecha": d["fecha_creacion"].isoformat(),
            "respuesta": d.get("respuesta", {}).get("texto", "")
        })

    return jsonify({"items": items})


@app.route("/resenas/historial", methods=["GET"])
def historial_resenas():
    cedula = request.args.get("cedula", type=int)
    rol = request.args.get("rol")

    if cedula is None or rol not in ["pasajero", "conductor"]:
        return jsonify({"error": "Parametros invalidos"}), 400

    filtro = {f"{rol}.cedula": cedula}

    items = []

    for d in db.resenas_pasajero_conductor.find(
        filtro
    ).sort("fecha_creacion", -1):

        items.append({
            "id": str(d["_id"]),
            "id_viaje": d["id_viaje"],
            "conductor": d["conductor"]["nombre"] + " " +
                         d["conductor"]["apellido"],
            "pasajero": d["pasajero"]["nombre"] + " " +
                        d["pasajero"]["apellido"],
            "calificacion": d["calificacion"],
            "comentario": d["comentario"],
            "estado": d["estado"],
            "utilidad": d["utilidad"],
            "fecha": d["fecha_creacion"].isoformat(),
            "respondida": "Si" if d.get("respuesta") else "No",
            "respuesta": d.get("respuesta", {}).get("texto", "")
        })

    return jsonify({"items": items})



from bson import ObjectId
from datetime import datetime, timezone

@app.route("/resenas/gestionar", methods=["POST"])
def gestionar_resena():

    datos = request.get_json(silent=True) or {}
    accion = datos.get("accion")
    rol = datos.get("rol")

    try:
        cedula = int(datos["cedula"])
        oid = ObjectId(datos["id"])
    except (ValueError, TypeError, KeyError):
        return jsonify({"error": "Datos invalidos"}), 400
    except Exception:
        return jsonify({"error": "ID invalido"}), 400

    permisos = {
        "pasajero": ["editar", "eliminar"],
        "conductor": ["responder", "eliminar"]
    }

    if accion not in permisos.get(rol, []):
        return jsonify({"error": "Operacion no permitida"}), 403

    filtro = {
        "_id": oid,
        f"{rol}.cedula": cedula,
        "estado": {"$in": ["publicada", "destacada"]}
    }

    coleccion = db.resenas_pasajero_conductor
    actual = coleccion.find_one(filtro)

    if not actual:
        return jsonify({
            "error": "Resena inexistente, eliminada o no autorizada"
        }), 404

    ahora = datetime.now(timezone.utc)

    if accion == "editar":

        try:
            nota = int(datos["calificacion"])
        except (ValueError, TypeError, KeyError):
            return jsonify({"error": "Calificacion invalida"}), 400

        comentario = str(datos.get("comentario") or "").strip()

        if nota not in range(1, 6) or not 1 <= len(comentario) <= 1000:
            return jsonify({"error": "Calificacion o comentario invalido"}), 400

        cambios = {
            "calificacion": nota,
            "comentario": comentario,
            "fecha_edicion": ahora
        }

    elif accion == "responder":

        texto = str(datos.get("respuesta") or "").strip()

        if not 1 <= len(texto) <= 500:
            return jsonify({"error": "Respuesta invalida"}), 400

        respuesta = actual.get("respuesta")

        if respuesta:
            cambios = {
                "respuesta.texto": texto,
                "respuesta.fecha_edicion": ahora
            }
        else:
            cambios = {
                "respuesta": {
                    "texto": texto,
                    "fecha_respuesta": ahora
                }
            }

    elif accion == "eliminar":

        motivo = str(datos.get("motivo") or "").strip()

        if len(motivo) > 300:
            return jsonify({"error": "Motivo demasiado largo"}), 400

        if rol == "conductor" and not motivo:
            return jsonify({"error": "Indique el motivo"}), 400

        cambios = {
            "estado": "eliminada",
            "eliminacion": {
                "fecha_eliminacion": ahora,
                "eliminada_por": rol,
                "motivo": motivo
            }
        }

    resultado = coleccion.update_one(
        filtro,
        {"$set": cambios}
    )

    if resultado.matched_count == 0:
        return jsonify({"error": "No se pudo actualizar"}), 409

    return jsonify({
        "estado": "ok",
        "mensaje": "Operacion realizada correctamente"
    })



from datetime import datetime

def filtro_fechas():
    inicio = request.args.get("inicio", "2026-01-01")
    fin = request.args.get("fin", "2027-01-01")

    return {
        "$gte": datetime.fromisoformat(inicio),
        "$lt": datetime.fromisoformat(fin)
    }

def agregar(pipeline):
    return list(
        db.resenas_pasajero_conductor.aggregate(pipeline)
    )

def filtro_publicadas():
    return {"$in": ["publicada", "destacada"]}


@app.route("/rfc1")
def rfc1():
    filtro = {
        "estado": filtro_publicadas(),
        "fecha_creacion": filtro_fechas()
    }

    zona = request.args.get("zona")

    if zona:
        filtro["conductor.zona_origen"] = zona

    items = agregar([
        {"$match": filtro},
        {"$group": {
            "_id": "$conductor.cedula",
            "nombre": {"$first": "$conductor.nombre"},
            "apellido": {"$first": "$conductor.apellido"},
            "zona": {"$first": "$conductor.zona_origen"},
            "promedio": {"$avg": "$calificacion"},
            "total": {"$sum": 1},
            "viajes": {"$addToSet": "$id_viaje"}
        }},
        {"$sort": {"promedio": -1, "total": -1, "_id": 1}},
        {"$limit": 10},
        {"$project": {
            "_id": 0,
            "cedula": "$_id",
            "conductor": {"$concat": ["$nombre", " ", "$apellido"]},
            "zona": 1,
            "promedio": {"$round": ["$promedio", 2]},
            "total": 1,
            "viajes_resenados": {"$size": "$viajes"}
        }}
    ])

    return jsonify({"items": items})


@app.route("/rfc2")
def rfc2():
    cedula = request.args.get("cedula", type=int)
    anio = request.args.get("anio", 2026, type=int)

    filtro = {
        "estado": filtro_publicadas(),
        "fecha_creacion": {
            "$gte": datetime(anio, 1, 1),
            "$lt": datetime(anio + 1, 1, 1)
        }
    }

    if cedula:
        filtro["conductor.cedula"] = cedula

    items = agregar([
        {"$match": filtro},
        {"$group": {
            "_id": {
                "cedula": "$conductor.cedula",
                "mes": {"$month": "$fecha_creacion"}
            },
            "nombre": {"$first": "$conductor.nombre"},
            "apellido": {"$first": "$conductor.apellido"},
            "promedio": {"$avg": "$calificacion"},
            "total": {"$sum": 1}
        }},
        {"$sort": {"_id.cedula": 1, "_id.mes": 1}},
        {"$project": {
            "_id": 0,
            "cedula": "$_id.cedula",
            "mes": "$_id.mes",
            "conductor": {"$concat": ["$nombre", " ", "$apellido"]},
            "promedio": {"$round": ["$promedio", 2]},
            "total": 1
        }}
    ])

    return jsonify({"items": items})


@app.route("/rfc3")
def rfc3():

    items = agregar([
        {"$match": {"estado": filtro_publicadas()}},
        {"$group": {
            "_id": "$conductor.cedula",
            "nombre": {"$first": "$conductor.nombre"},
            "apellido": {"$first": "$conductor.apellido"},
            "universidad": {"$first": "$conductor.universidad"},
            "zona": {"$first": "$conductor.zona_origen"},
            "promedio": {"$avg": "$calificacion"},
            "total": {"$sum": 1},
            "respondidas": {"$sum": {
                "$cond": [
                    {"$ne": [
                        {"$ifNull": ["$respuesta.texto", ""]}, ""
                    ]}, 1, 0
                ]
            }}
        }},
        {"$project": {
            "_id": 0,
            "cedula": "$_id",
            "conductor": {"$concat": ["$nombre", " ", "$apellido"]},
            "universidad": 1,
            "zona": 1,
            "promedio": {"$round": ["$promedio", 2]},
            "total": 1,
            "porcentaje_respuesta": {"$round": [
                {"$multiply": [
                    {"$divide": ["$respondidas", "$total"]}, 100
                ]}, 2
            ]}
        }}
    ])

    zonas = agregar([
        {"$match": {"estado": filtro_publicadas()}},
        {"$group": {
            "_id": "$conductor.zona_origen",
            "promedio": {"$avg": "$calificacion"}
        }}
    ])

    promedios = {z["_id"]: z["promedio"] for z in zonas}

    for d in items:
        d["promedio_zonal"] = round(promedios[d["zona"]], 2)
        d["debajo_promedio"] = (
            "Si" if d["promedio"] < d["promedio_zonal"] else "No"
        )

    universidad = request.args.get("universidad")

    if universidad:
        items = [
            d for d in items
            if d["universidad"] == universidad
        ]

    return jsonify({"items": items})


@app.route("/rfa1")
def rfa1():
    cedula = request.args.get("cedula", type=int)

    if not cedula:
        return jsonify({"error": "Conductor requerido"}), 400

    filtro = {
        "conductor.cedula": cedula,
        "fecha_creacion": filtro_fechas()
    }

    items = agregar([
        {"$match": filtro},
        {"$group": {
            "_id": None,
            "promedio": {"$avg": {
                "$cond": [
                    {"$ne": ["$estado", "eliminada"]},
                    "$calificacion", None
                ]
            }},
            "total": {"$sum": 1},
            "eliminadas": {"$sum": {
                "$cond": [
                    {"$eq": ["$estado", "eliminada"]}, 1, 0
                ]
            }},
            "respondidas": {"$sum": {
                "$cond": [
                    {"$ne": [
                        {"$ifNull": ["$respuesta.texto", ""]}, ""
                    ]}, 1, 0
                ]
            }}
        }},
        {"$project": {
            "_id": 0,
            "promedio": {"$round": ["$promedio", 2]},
            "total": 1,
            "eliminadas": 1,
            "respondidas": 1,
            "porcentaje_respuesta": {"$round": [
                {"$multiply": [
                    {"$divide": ["$respondidas", "$total"]}, 100
                ]}, 2
            ]}
        }}
    ])

    return jsonify({"items": items})


@app.route("/rfa2")
def rfa2():
    cedula = request.args.get("cedula", type=int)

    if not cedula:
        return jsonify({"error": "Pasajero requerido"}), 400

    filtro = {
        "pasajero.cedula": cedula,
        "fecha_creacion": filtro_fechas()
    }

    escritas = agregar([
        {"$match": filtro},
        {"$group": {
            "_id": None,
            "total": {"$sum": 1},
            "promedio_otorgado": {"$avg": "$calificacion"},
            "respondidas": {"$sum": {
                "$cond": [
                    {"$ne": [
                        {"$ifNull": ["$respuesta.texto", ""]}, ""
                    ]}, 1, 0
                ]
            }}
        }}
    ])

    recibidas = list(db.calificaciones.aggregate([
        {"$match": filtro},
        {"$group": {
            "_id": None,
            "promedio_recibido": {"$avg": "$puntuacion"},
            "total_recibidas": {"$sum": 1}
        }}
    ]))

    a = escritas[0] if escritas else {}
    b = recibidas[0] if recibidas else {}

    return jsonify({"items": [{
        "total": a.get("total", 0),
        "respondidas": a.get("respondidas", 0),
        "promedio_otorgado": (
            round(a["promedio_otorgado"], 2)
            if a.get("promedio_otorgado") is not None else None
        ),
        "promedio_recibido": (
            round(b["promedio_recibido"], 2)
            if b.get("promedio_recibido") is not None else None
        ),
        "total_recibidas": b.get("total_recibidas", 0)
    }]})



from pymongo.errors import DuplicateKeyError, OperationFailure

@app.route("/reputacion/crear", methods=["POST"])
def crear_reputacion():

    d = request.get_json(silent=True) or {}
    tipo = d.get("tipo")

    if tipo not in ["resena", "calificacion"]:
        return jsonify({"error": "Tipo invalido"}), 400

    try:
        nota = float(d["puntuacion"])
        if nota not in (1, 2, 3, 4, 5):
            raise ValueError()

        nota = int(nota)
        viaje = int(d["id_viaje"])
        conductor = d["conductor"]
        pasajero = d["pasajero"]

    except (ValueError, TypeError, KeyError):
        return jsonify({"error": "Datos invalidos"}), 400

    comentario = str(d.get("comentario") or "").strip()

    documento = {
        "id_viaje": viaje,
        "conductor": conductor,
        "pasajero": pasajero,
        "fecha_creacion": datetime.now(timezone.utc)
    }

    if tipo == "resena":
        if not 1 <= len(comentario) <= 1000:
            return jsonify({"error": "Comentario obligatorio"}), 400

        documento.update({
            "calificacion": nota,
            "comentario": comentario,
            "estado": "publicada",
            "utilidad": 0
        })

        coleccion = db.resenas_pasajero_conductor

    else:
        if len(comentario) > 200:
            return jsonify({"error": "Maximo 200 caracteres"}), 400

        documento["puntuacion"] = nota

        if comentario:
            documento["comentario"] = comentario

        coleccion = db.calificaciones

    try:
        resultado = coleccion.insert_one(documento)

    except DuplicateKeyError:
        return jsonify({
            "error": "Este viaje ya fue calificado o resenado"
        }), 409

    except OperationFailure:
        return jsonify({
            "error": "El documento incumple el esquema"
        }), 400

    return jsonify({
        "estado": "ok",
        "id": str(resultado.inserted_id)
    }), 201


@app.route("/calificaciones/publicas")
def calificaciones_publicas():

    items = []

    for d in db.calificaciones.find({}).sort("fecha_creacion", -1):
        items.append({
            "pasajero": d["pasajero"]["nombre"] + " " +
                        d["pasajero"]["apellido"],
            "conductor": d["conductor"]["nombre"] + " " +
                         d["conductor"]["apellido"],
            "puntuacion": d["puntuacion"],
            "comentario": d.get("comentario", ""),
            "fecha": d["fecha_creacion"].isoformat()
        })

    return jsonify({"items": items})


if __name__ == "__main__":
    client.admin.command("ping")
    print("MongoDB conectado correctamente")
    print("API KEY:", API_KEY)
    app.run(host="127.0.0.1", port=8000, debug=False)
