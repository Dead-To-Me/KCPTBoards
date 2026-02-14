import sqlite3
import json
import hashlib
import secrets


class Database:
    def __init__(self, db_name="bd.db"):
        self.db_name = db_name
        self.init_db()

    def get_connection(self):
        return sqlite3.connect(self.db_name)

    def init_db(self):
        conn = self.get_connection()
        cursor = conn.cursor()

        # Таблица пользователей
        cursor.execute('''
                       CREATE TABLE IF NOT EXISTS users
                       (
                           id
                           INTEGER
                           PRIMARY
                           KEY
                           AUTOINCREMENT,
                           email
                           TEXT
                           UNIQUE
                           NOT
                           NULL,
                           name
                           TEXT
                           NOT
                           NULL,
                           password_hash
                           TEXT
                           NOT
                           NULL,
                           created_at
                           TIMESTAMP
                           DEFAULT
                           CURRENT_TIMESTAMP
                       )
                       ''')

        # Таблица досок
        cursor.execute('''
                       CREATE TABLE IF NOT EXISTS boards
                       (
                           id
                           INTEGER
                           PRIMARY
                           KEY
                           AUTOINCREMENT,
                           title
                           TEXT
                           NOT
                           NULL,
                           owner_id
                           INTEGER
                           NOT
                           NULL,
                           is_public
                           BOOLEAN
                           DEFAULT
                           0,
                           public_hash
                           TEXT
                           UNIQUE,
                           created_at
                           TIMESTAMP
                           DEFAULT
                           CURRENT_TIMESTAMP,
                           FOREIGN
                           KEY
                       (
                           owner_id
                       ) REFERENCES users
                       (
                           id
                       )
                           )
                       ''')

        # Таблица доступа к доскам
        cursor.execute('''
                       CREATE TABLE IF NOT EXISTS board_access
                       (
                           id
                           INTEGER
                           PRIMARY
                           KEY
                           AUTOINCREMENT,
                           board_id
                           INTEGER
                           NOT
                           NULL,
                           user_id
                           INTEGER
                           NOT
                           NULL,
                           can_edit
                           BOOLEAN
                           DEFAULT
                           1,
                           created_at
                           TIMESTAMP
                           DEFAULT
                           CURRENT_TIMESTAMP,
                           FOREIGN
                           KEY
                       (
                           board_id
                       ) REFERENCES boards
                       (
                           id
                       ),
                           FOREIGN KEY
                       (
                           user_id
                       ) REFERENCES users
                       (
                           id
                       ),
                           UNIQUE
                       (
                           board_id,
                           user_id
                       )
                           )
                       ''')

        # Таблица объектов на доске
        cursor.execute('''
                       CREATE TABLE IF NOT EXISTS board_objects
                       (
                           id
                           INTEGER
                           PRIMARY
                           KEY
                           AUTOINCREMENT,
                           board_id
                           INTEGER
                           NOT
                           NULL,
                           object_id
                           TEXT
                           NOT
                           NULL,
                           type
                           TEXT
                           NOT
                           NULL,
                           data
                           TEXT
                           NOT
                           NULL,
                           focused_by
                           INTEGER,
                           updated_at
                           TIMESTAMP
                           DEFAULT
                           CURRENT_TIMESTAMP,
                           FOREIGN
                           KEY
                       (
                           board_id
                       ) REFERENCES boards
                       (
                           id
                       ),
                           FOREIGN KEY
                       (
                           focused_by
                       ) REFERENCES users
                       (
                           id
                       )
                           )
                       ''')

        # Таблица лайков
        cursor.execute('''
                       CREATE TABLE IF NOT EXISTS board_likes
                       (
                           id
                           INTEGER
                           PRIMARY
                           KEY
                           AUTOINCREMENT,
                           board_id
                           INTEGER
                           NOT
                           NULL,
                           user_id
                           INTEGER
                           NOT
                           NULL,
                           created_at
                           TIMESTAMP
                           DEFAULT
                           CURRENT_TIMESTAMP,
                           FOREIGN
                           KEY
                       (
                           board_id
                       ) REFERENCES boards
                       (
                           id
                       ),
                           FOREIGN KEY
                       (
                           user_id
                       ) REFERENCES users
                       (
                           id
                       ),
                           UNIQUE
                       (
                           board_id,
                           user_id
                       )
                           )
                       ''')

        conn.commit()
        conn.close()

    def create_user(self, email, name, password):
        conn = self.get_connection()
        cursor = conn.cursor()

        password_hash = hashlib.sha256(password.encode()).hexdigest()

        try:
            cursor.execute(
                "INSERT INTO users (email, name, password_hash) VALUES (?, ?, ?)",
                (email, name, password_hash)
            )
            conn.commit()
            user_id = cursor.lastrowid
            return self.get_user_by_id(user_id)
        except sqlite3.IntegrityError:
            return None
        finally:
            conn.close()

    def get_user_by_email(self, email):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM users WHERE email = ?", (email,))
        user = cursor.fetchone()
        conn.close()

        if user:
            return {
                "id": user[0],
                "email": user[1],
                "name": user[2],
                "password_hash": user[3],
                "created_at": user[4]
            }
        return None

    def get_user_by_id(self, user_id):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
        user = cursor.fetchone()
        conn.close()

        if user:
            return {
                "id": user[0],
                "email": user[1],
                "name": user[2],
                "password_hash": user[3],
                "created_at": user[4]
            }
        return None

    def verify_user(self, email, password):
        user = self.get_user_by_email(email)
        if user:
            password_hash = hashlib.sha256(password.encode()).hexdigest()
            if user["password_hash"] == password_hash:
                return user
        return None

    def create_board(self, title, owner_id):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute(
            "INSERT INTO boards (title, owner_id) VALUES (?, ?)",
            (title, owner_id)
        )
        conn.commit()
        board_id = cursor.lastrowid

        self.give_board_access(board_id, owner_id, True)

        board = self.get_board_by_id(board_id)
        conn.close()
        return board

    def get_board_by_id(self, board_id):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM boards WHERE id = ?", (board_id,))
        board = cursor.fetchone()
        conn.close()

        if board:
            return {
                "id": board[0],
                "title": board[1],
                "owner_id": board[2],
                "is_public": bool(board[3]),
                "public_hash": board[4],
                "created_at": board[5]
            }
        return None

    def get_user_boards(self, user_id):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute('''
                       SELECT DISTINCT b.*
                       FROM boards b
                                LEFT JOIN board_access ba ON b.id = ba.board_id
                       WHERE b.owner_id = ?
                          OR ba.user_id = ?
                       ''', (user_id, user_id))

        boards = cursor.fetchall()
        conn.close()

        result = []
        for board in boards:
            result.append({
                "id": board[0],
                "title": board[1],
                "owner_id": board[2],
                "is_public": bool(board[3]),
                "public_hash": board[4],
                "created_at": board[5]
            })
        return result

    def get_public_boards(self):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM boards WHERE is_public = 1")
        boards = cursor.fetchall()
        conn.close()

        result = []
        for board in boards:
            board_data = {
                "id": board[0],
                "title": board[1],
                "owner_id": board[2],
                "is_public": bool(board[3]),
                "public_hash": board[4],
                "created_at": board[5],
                "likes_count": self.get_board_likes_count(board[0])
            }
            result.append(board_data)
        return result

    def make_board_public(self, board_id):
        conn = self.get_connection()
        cursor = conn.cursor()

        public_hash = secrets.token_urlsafe(16)

        cursor.execute(
            "UPDATE boards SET is_public = 1, public_hash = ? WHERE id = ?",
            (public_hash, board_id)
        )
        conn.commit()
        conn.close()
        return public_hash

    def get_board_by_hash(self, public_hash):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM boards WHERE public_hash = ?", (public_hash,))
        board = cursor.fetchone()
        conn.close()

        if board:
            return {
                "id": board[0],
                "title": board[1],
                "owner_id": board[2],
                "is_public": bool(board[3]),
                "public_hash": board[4],
                "created_at": board[5]
            }
        return None

    def give_board_access(self, board_id, user_id, can_edit=True):
        conn = self.get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute(
                "INSERT OR REPLACE INTO board_access (board_id, user_id, can_edit) VALUES (?, ?, ?)",
                (board_id, user_id, can_edit)
            )
            conn.commit()
        except:
            pass
        finally:
            conn.close()

    def can_edit_board(self, board_id, user_id):
        conn = self.get_connection()
        cursor = conn.cursor()

        # Проверяем владельца
        cursor.execute("SELECT * FROM boards WHERE id = ? AND owner_id = ?", (board_id, user_id))
        if cursor.fetchone():
            conn.close()
            return True

        # Проверяем доступ
        cursor.execute(
            "SELECT * FROM board_access WHERE board_id = ? AND user_id = ? AND can_edit = 1",
            (board_id, user_id)
        )
        result = cursor.fetchone() is not None
        conn.close()
        return result

    def get_board_objects(self, board_id):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute('''
                       SELECT bo.*, u.name as focused_by_name
                       FROM board_objects bo
                                LEFT JOIN users u ON bo.focused_by = u.id
                       WHERE bo.board_id = ?
                       ''', (board_id,))

        objects = cursor.fetchall()
        conn.close()

        result = []
        for obj in objects:
            result.append({
                "id": obj[2],  # object_id
                "type": obj[3],
                "data": json.loads(obj[4]),
                "focused_by": obj[5],
                "focused_by_name": obj[7],
                "updated_at": obj[6]
            })
        return result

    def save_board_object(self, board_id, object_id, obj_type, data):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute(
            "SELECT id FROM board_objects WHERE board_id = ? AND object_id = ?",
            (board_id, object_id)
        )
        existing = cursor.fetchone()

        if existing:
            cursor.execute('''
                           UPDATE board_objects
                           SET data       = ?,
                               updated_at = CURRENT_TIMESTAMP
                           WHERE board_id = ?
                             AND object_id = ?
                           ''', (json.dumps(data), board_id, object_id))
        else:
            cursor.execute('''
                           INSERT INTO board_objects (board_id, object_id, type, data)
                           VALUES (?, ?, ?, ?)
                           ''', (board_id, object_id, obj_type, json.dumps(data)))

        conn.commit()
        conn.close()

    def delete_board_object(self, board_id, object_id):
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "DELETE FROM board_objects WHERE board_id = ? AND object_id = ?",
            (board_id, object_id)
        )
        conn.commit()
        conn.close()

    def set_object_focus(self, board_id, object_id, user_id):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute(
            "SELECT focused_by FROM board_objects WHERE board_id = ? AND object_id = ?",
            (board_id, object_id)
        )
        result = cursor.fetchone()

        if result and result[0] is not None and result[0] != user_id:
            conn.close()
            return False

        cursor.execute('''
                       UPDATE board_objects
                       SET focused_by = ?,
                           updated_at = CURRENT_TIMESTAMP
                       WHERE board_id = ?
                         AND object_id = ?
                       ''', (user_id, board_id, object_id))

        conn.commit()
        conn.close()
        return True

    def release_object_focus(self, board_id, object_id):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute('''
                       UPDATE board_objects
                       SET focused_by = NULL,
                           updated_at = CURRENT_TIMESTAMP
                       WHERE board_id = ?
                         AND object_id = ?
                       ''', (board_id, object_id))

        conn.commit()
        conn.close()

    def like_board(self, board_id, user_id):
        conn = self.get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute(
                "INSERT INTO board_likes (board_id, user_id) VALUES (?, ?)",
                (board_id, user_id)
            )
            conn.commit()
        except sqlite3.IntegrityError:
            pass
        finally:
            conn.close()

    def unlike_board(self, board_id, user_id):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute(
            "DELETE FROM board_likes WHERE board_id = ? AND user_id = ?",
            (board_id, user_id)
        )
        conn.commit()
        conn.close()

    def get_board_likes_count(self, board_id):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute(
            "SELECT COUNT(*) FROM board_likes WHERE board_id = ?",
            (board_id,)
        )
        count = cursor.fetchone()[0]
        conn.close()
        return count

    def has_user_liked(self, board_id, user_id):
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute(
            "SELECT * FROM board_likes WHERE board_id = ? AND user_id = ?",
            (board_id, user_id)
        )
        result = cursor.fetchone() is not None
        conn.close()
        return result