from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from database import Database

app = FastAPI()

app.mount("/static", StaticFiles(directory="static"), name="static")

# CORS настройки
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

db = Database()


# WebSocket
class ConnectionManager:
    def __init__(self):
        self.active_connections = {}

    def disconnect(self, websocket, board_id):
        if board_id in self.active_connections:
            if websocket in self.active_connections[board_id]:
                self.active_connections[board_id].remove(websocket)

    async def broadcast(self, board_id, message):
        if board_id in self.active_connections:
            for connection in self.active_connections[board_id]:
                try:
                    await connection.send_json(message)
                except:
                    pass


manager = ConnectionManager()


async def verify_board_access(websocket: WebSocket, board_id: int, user):
    board = db.get_board_by_id(board_id)
    if not board:
        await websocket.close(code=1008, reason="Доска не найдена")
        return None

    if not board["is_public"]:
        if not user:
            await websocket.close(code=1008, reason="Не авторизован")
            return None

        if not db.can_edit_board(board_id, user["id"]):
            await websocket.close(code=1008, reason="Нет доступа к доске")
            return None

    if user:
        board["can_edit"] = db.can_edit_board(board_id, user["id"])
    else:
        board["can_edit"] = False

    return board


def add_connection_to_board(board_id: int, websocket: WebSocket):
    if board_id not in manager.active_connections:
        manager.active_connections[board_id] = []
    manager.active_connections[board_id].append(websocket)


async def broadcast_to_others(board_id: int, websocket: WebSocket, message: dict):
    if board_id not in manager.active_connections:
        return

    for conn in manager.active_connections[board_id][:]:
        if conn == websocket:
            continue

        try:
            await conn.send_json(message)
        except:
            if conn in manager.active_connections[board_id]:
                manager.active_connections[board_id].remove(conn)


async def broadcast_to_all(board_id: int, message: dict):
    if board_id not in manager.active_connections:
        return

    for conn in manager.active_connections[board_id][:]:
        try:
            await conn.send_json(message)
        except:
            if conn in manager.active_connections[board_id]:
                manager.active_connections[board_id].remove(conn)


async def handle_object_update(board_id: int, websocket: WebSocket, message: dict, user):
    obj = message["object"]
    db.save_board_object(board_id, obj["id"], obj["type"], obj["data"])

    await broadcast_to_others(board_id, websocket, {
        "type": "object_updated",
        "object": obj,
        "user": user["name"] if user else "Гость"
    })


async def handle_object_delete(board_id: int, websocket: WebSocket, message: dict, user):
    object_id = message["object_id"]
    db.delete_board_object(board_id, object_id)

    await broadcast_to_others(board_id, websocket, {
        "type": "object_deleted",
        "object_id": object_id,
        "user": user["name"] if user else "Гость"
    })


async def handle_focus(board_id: int, websocket: WebSocket, message: dict, user):
    object_id = message["object_id"]

    if not user:
        await websocket.send_json({
            "type": "focus_error",
            "object_id": object_id,
            "message": "Требуется авторизация"
        })
        return

    success = db.set_object_focus(board_id, object_id, user["id"])

    if success:
        await broadcast_to_all(board_id, {
            "type": "object_focused",
            "object_id": object_id,
            "user_id": user["id"],
            "user_name": user["name"]
        })
    else:
        await websocket.send_json({
            "type": "focus_error",
            "object_id": object_id,
            "message": "Объект уже редактируется другим пользователем"
        })


async def handle_blur(board_id: int, message: dict, user):
    object_id = message["object_id"]

    if user:
        db.release_object_focus(board_id, object_id)

    await broadcast_to_all(board_id, {
        "type": "object_blurred",
        "object_id": object_id,
        "user_id": user["id"] if user else None,
        "user_name": user["name"] if user else "Гость"
    })


def check_edit_permission(user, board_id: int):
    if not user:
        return False
    return db.can_edit_board(board_id, user["id"])


def get_token_user(request):
    auth_header = request.headers.get("Authorization")
    if not auth_header:
        raise HTTPException(status_code=401, detail="Не авторизован")

    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Неверный формат токена")

    token = auth_header.replace("Bearer ", "")

    try:
        user_id = int(token)
    except:
        raise HTTPException(status_code=401, detail="Неверный токен")

    user = db.get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=401, detail="Пользователь не найден")

    return user


def validate_email(email):
    if not email:
        return False
    if '@' not in email or '.' not in email:
        return False
    return True


def validate_name(name):
    if not name:
        return False
    for char in name:
        if not char.isalpha() or ord(char) > 127:
            return False
    return True


def validate_password(password):
    if len(password) < 8:
        return False

    has_digit = False
    has_special = False
    special_chars = "!@#$%^&*(),.?\":{}|<>"

    for char in password:
        if char.isdigit():
            has_digit = True
        if char in special_chars:
            has_special = True

    return has_digit and has_special


@app.post("/api/register")
async def register(request: Request):
    try:
        body = await request.json()
    except:
        raise HTTPException(status_code=400, detail="Неверный формат запроса")

    email = body.get("email", "")
    name = body.get("name", "")
    password = body.get("password", "")

    errors = {}

    # Валидация email
    if not email or '@' not in email or '.' not in email:
        errors["email"] = "Введите корректный email"

    # Валидация имени
    if not name:
        errors["name"] = "Введите имя"
    else:
        for char in name:
            if not char.isalpha() or ord(char) > 127:
                errors["name"] = "Имя должно содержать только латиницу"
                break

    # Валидация пароля
    if len(password) < 8:
        errors["password"] = "Пароль должен быть не менее 8 символов"
    elif not any(c.isdigit() for c in password):
        errors["password"] = "Пароль должен содержать цифры"
    elif not any(c in "!@#$%^&*(),.?\":{}|<>" for c in password):
        errors["password"] = "Пароль должен содержать спецсимволы"

    # Если есть ошибки - возвращаем
    if errors:
        raise HTTPException(status_code=400, detail=errors)

    # Проверяем, не занят ли email
    existing_user = db.get_user_by_email(email)
    if existing_user:
        raise HTTPException(status_code=400, detail={"email": "Email уже зарегистрирован"})

    # Создаем пользователя
    user = db.create_user(email, name, password)
    if not user:
        raise HTTPException(status_code=400, detail="Ошибка при регистрации")

    return {"message": "Регистрация успешна"}


@app.post("/api/login")
async def login(request: Request):
    try:
        body = await request.json()
    except:
        raise HTTPException(status_code=400, detail="Неверный формат запроса")

    email = body.get("email", "")
    password = body.get("password", "")

    errors = {}

    if not email:
        errors["email"] = "Введите email"
    if not password:
        errors["password"] = "Введите пароль"

    if errors:
        raise HTTPException(status_code=400, detail=errors)

    user = db.verify_user(email, password)
    if not user:
        raise HTTPException(status_code=401, detail="Неверный email или пароль")

    return {
        "token": str(user["id"]),
        "user": {
            "id": user["id"],
            "email": user["email"],
            "name": user["name"]
        }
    }


@app.post("/api/boards")
async def create_board(request: Request):
    user = get_token_user(request)
    try:
        body = await request.json()
    except:
        raise HTTPException(status_code=400, detail="Неверный формат запроса")

    title = body.get("title", "")
    if not title:
        raise HTTPException(status_code=400, detail={"title": "Введите название доски"})

    board = db.create_board(title, user["id"])
    return board


@app.get("/api/me")
def get_current_user(request: Request):
    user = get_token_user(request)
    return {
        "id": user["id"],
        "email": user["email"],
        "name": user["name"]
    }


@app.get("/api/boards")
def get_my_boards(request: Request):
    user = get_token_user(request)
    boards = db.get_user_boards(user["id"])

    for board in boards:
        board["likes_count"] = db.get_board_likes_count(board["id"])
        board["is_liked"] = db.has_user_liked(board["id"], user["id"])

        owner = db.get_user_by_id(board["owner_id"])
        board["owner_name"] = owner["name"] if owner else "Неизвестно"

    return boards


@app.post("/api/boards/{board_id}/share")
async def share_board(board_id: int, request: Request):
    user = get_token_user(request)

    if not db.can_edit_board(board_id, user["id"]):
        raise HTTPException(status_code=403, detail="Нет прав для редактирования")

    try:
        body = await request.json()
    except:
        raise HTTPException(status_code=400, detail="Неверный формат запроса")

    email = body.get("email", "")

    if not validate_email(email):
        raise HTTPException(status_code=400, detail={"email": "Введите корректный email"})

    target_user = db.get_user_by_email(email)
    if not target_user:
        raise HTTPException(status_code=404, detail={"email": "Пользователь не найден"})

    if target_user["id"] == user["id"]:
        raise HTTPException(status_code=400, detail={"email": "Это ваш email"})

    db.give_board_access(board_id, target_user["id"], True)

    return {"message": f"Доступ предоставлен пользователю {target_user['name']}"}


@app.post("/api/boards/{board_id}/public")
def make_board_public(board_id: int, request: Request):
    user = get_token_user(request)

    board = db.get_board_by_id(board_id)
    if not board:
        raise HTTPException(status_code=404, detail="Доска не найдена")

    if board["owner_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Только владелец может сделать доску публичной")

    public_hash = db.make_board_public(board_id)
    return {"public_url": f"/board/{public_hash}"}


@app.get("/api/public/boards/{hash}")
def get_public_board_by_hash(hash: str):
    board = db.get_board_by_hash(hash)
    if not board:
        raise HTTPException(status_code=404, detail="Доска не найдена")

    objects = db.get_board_objects(board["id"])
    board["objects"] = objects

    return board


@app.get("/api/public/boards")
def get_public_boards(request: Request):
    user = None
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header.replace("Bearer ", "")
        try:
            user = db.get_user_by_id(int(token))
        except:
            pass

    boards = db.get_public_boards()

    # Добавляем информацию о лайке и имя владельца
    result = []
    for board in boards:
        board_data = dict(board)
        board_data["likes_count"] = db.get_board_likes_count(board["id"])
        board_data["is_liked"] = db.has_user_liked(board["id"], user["id"]) if user else False

        owner = db.get_user_by_id(board["owner_id"])
        board_data["owner_name"] = owner["name"] if owner else "Неизвестно"

        result.append(board_data)

    # Сортировка по лайкам
    sort_order = request.query_params.get("sort")
    if sort_order == "asc":
        # По возрастанию
        result.sort(key=lambda x: x["likes_count"])
    else:
        # По убыванию (по умолчанию)
        result.sort(key=lambda x: x["likes_count"], reverse=True)

    return result


@app.get("/board/{hash}", response_class=HTMLResponse)
async def get_public_board_page(hash: str):
    board = db.get_board_by_hash(hash)
    if not board:
        return HTMLResponse(content="<h1>Доска не найдена</h1>", status_code=404)

    # Отдаем index.html (фронтенд сам загрузит данные доски)
    try:
        with open("index.html", "r", encoding="utf-8") as f:
            html = f.read()
        return HTMLResponse(content=html)
    except FileNotFoundError:
        return HTMLResponse(content="<h1>Файл index.html не найден</h1>")


# Лайки
@app.post("/api/boards/{board_id}/like")
def like_board(board_id: int, request: Request):
    user = get_token_user(request)

    board = db.get_board_by_id(board_id)
    if not board:
        raise HTTPException(status_code=404, detail="Доска не найдена")

    db.like_board(board_id, user["id"])
    return {"likes_count": db.get_board_likes_count(board_id)}


@app.delete("/api/boards/{board_id}/like")
def unlike_board(board_id: int, request: Request):
    user = get_token_user(request)

    board = db.get_board_by_id(board_id)
    if not board:
        raise HTTPException(status_code=404, detail="Доска не найдена")

    db.unlike_board(board_id, user["id"])
    return {"likes_count": db.get_board_likes_count(board_id)}


@app.get("/api/boards/{board_id}/objects")
def get_board_objects(board_id: int, request: Request):
    user = get_token_user(request)

    if not db.can_edit_board(board_id, user["id"]):
        raise HTTPException(status_code=403, detail="Нет доступа к доске")

    objects = db.get_board_objects(board_id)
    return objects


@app.get("/api/boards/{board_id}")
async def get_board(board_id: int, request: Request):
    board = db.get_board_by_id(board_id)
    user = get_token_user(request)

    if not board:
        raise HTTPException(status_code=404, detail="Доска не найдена")

    if not db.can_edit_board(board_id, user["id"]):
        if not board['is_public']:
            raise HTTPException(status_code=403, detail="Нет доступа к доске")

    board["can_edit"] = db.can_edit_board(board_id, user["id"])
    return board


# WebSocket
@app.websocket("/ws/board/{board_id}")
async def websocket_endpoint(websocket: WebSocket, board_id: int):
    await websocket.accept()

    try:
        data = await websocket.receive_json()
        token = data.get("token")

        user = None
        if token:
            try:
                user = db.get_user_by_id(int(token))
            except:
                pass

        board = await verify_board_access(websocket, board_id, user)
        if not board:
            return

        add_connection_to_board(board_id, websocket)

        objects = db.get_board_objects(board_id)
        await websocket.send_json({"type": "init", "objects": objects})

        await process_messages(websocket, board_id, user)

    except WebSocketDisconnect:
        pass

    finally:
        manager.disconnect(websocket, board_id)


async def process_messages(websocket: WebSocket, board_id: int, user):
    while True:
        try:
            message = await websocket.receive_json()
            msg_type = message["type"]

            if msg_type in ["object_update", "object_delete", "focus", "blur"]:
                if not check_edit_permission(user, board_id):
                    error_msg = "Только просмотр. Войдите, чтобы редактировать." if not user else "У вас нет прав на редактирование этой доски"
                    await websocket.send_json({"type": "error", "message": error_msg})
                    continue

            if msg_type == "object_update":
                await handle_object_update(board_id, websocket, message, user)
            elif msg_type == "object_delete":
                await handle_object_delete(board_id, websocket, message, user)
            elif msg_type == "focus":
                await handle_focus(board_id, websocket, message, user)
            elif msg_type == "blur":
                await handle_blur(board_id, message, user)

        except WebSocketDisconnect:
            break
        except Exception as e:
            print(f"Ошибка при обработке сообщения: {e}")
            break


@app.get("/", response_class=HTMLResponse)
async def get_index():
    try:
        with open("index.html", "r", encoding="utf-8") as f:
            html = f.read()
        return HTMLResponse(content=html)
    except FileNotFoundError:
        return HTMLResponse(content="<h1>Файл index.html не найден</h1>")
