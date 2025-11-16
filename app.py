import os
import json
import time
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, render_template_string, redirect, url_for, session
from dotenv import load_dotenv

# ==============================================================================
# КОНФИГУРАЦИЯ / ИНИЦИАЛИЗАЦИЯ
# ==============================================================================

# Загрузка переменных окружения из файла .env
load_dotenv()

# Настройка Flask
app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY', 'default_secret_key_for_dev')

# Переменные из .env
TG_BOT_TOKEN = os.getenv('TG_BOT_TOKEN', 'YOUR_BOT_TOKEN')
APP_BASE_URL = os.getenv('APP_BASE_URL', 'http://127.0.0.1:5000')
SOCIAL_LINK_TELEGRAM = os.getenv('SOCIAL_LINK_TELEGRAM', 'https://t.me/telegram_default')
SOCIAL_LINK_TIKTOK = os.getenv('SOCIAL_LINK_TIKTOK', 'https://tiktok.com/@tiktok_default')
CUSTOM_HOME_TEXT = os.getenv('CUSTOM_HOME_TEXT', 'ДОБРО ПОЖАЛОВАТЬ!')
# Настройки Rate Limiter (защита от DDoS)
RATE_LIMIT_TIME_SECONDS = int(os.getenv('RATE_LIMIT_TIME_SECONDS', 60))
RATE_LIMIT_REQUESTS = int(os.getenv('RATE_LIMIT_REQUESTS', 10))

# ==============================================================================
# МОДУЛЬ УПРАВЛЕНИЯ ДАННЫМИ (ИМИТАЦИЯ DB)
# ==============================================================================

USERS_DB_FILE = 'users.json'
ANIME_DATA_FILE = 'anime_data.json'
users_db = {}
anime_data = {}

def load_data():
    """Загружает данные пользователей и аниме из JSON файлов."""
    global users_db, anime_data
    try:
        with open(USERS_DB_FILE, 'r', encoding='utf-8') as f:
            users_db = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        users_db = {}
    
    try:
        with open(ANIME_DATA_FILE, 'r', encoding='utf-8') as f:
            anime_data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        # Если файл не найден, используем пример данных из задания
        app.logger.error(f"Файл {ANIME_DATA_FILE} не найден. Используем заглушку.")
        anime_data = {
            "86": { "title_ru": "86", "poster_url": "...", "description": "...", "status": "...", "rating": "...", "seasons": [] },
            "GURREN_LAGANN": { "title_ru": "GURREN_LAGANN", "poster_url": "...", "description": "...", "status": "...", "rating": "...", "seasons": [] }
        }

def save_users_db():
    """Сохраняет базу данных пользователей в файл."""
    try:
        with open(USERS_DB_FILE, 'w', encoding='utf-8') as f:
            json.dump(users_db, f, ensure_ascii=False, indent=2)
    except Exception as e:
        app.logger.error(f"Ошибка сохранения users_db: {e}")

# Загружаем данные при старте
load_data()

# ==============================================================================
# МОДУЛЬ БЕЗОПАСНОСТИ (RATE LIMITER / ЗАЩИТА ОТ DDOS)
# ==============================================================================

# Хранилище для кэша запросов: {ip_address: [(timestamp, count)]}
request_cache = {}

@app.before_request
def rate_limit_middleware():
    """Middleware для ограничения скорости запросов (DDoS-защита)."""
    ip = request.remote_addr
    now = time.time()
    
    # Очищаем старые записи (кэш)
    request_cache[ip] = [t for t in request_cache.get(ip, []) if t > now - RATE_LIMIT_TIME_SECONDS]
    
    # Добавляем текущий запрос
    request_cache.setdefault(ip, []).append(now)
    
    # Проверяем лимит
    if len(request_cache[ip]) > RATE_LIMIT_REQUESTS:
        app.logger.warning(f"Rate limit exceeded for IP: {ip}")
        # Возвращаем 429 Too Many Requests
        return render_template_string(
            FRONTEND_HTML, 
            content_block="error-429",
            error_code="429",
            error_title="СЛИШКОМ МНОГО ЗАПРОСОВ",
            error_message="Вы превысили допустимое количество запросов. Пожалуйста, подождите и попробуйте снова."
        ), 429
    
    # Обновляем таймер сессии
    if 'tg_id' in session and session['tg_id']:
        session.permanent = True # Устанавливаем постоянную сессию
        app.permanent_session_lifetime = timedelta(days=7) # Срок хранения кэша (сессии)

# ==============================================================================
# МОДУЛЬ АУТЕНТИФИКАЦИИ / РЕГИСТРАЦИИ
# ==============================================================================

@app.route('/api/auth/register', methods=['POST'])
def register_user():
    """Обработка регистрации нового пользователя."""
    data = request.json
    nickname = data.get('nickname')
    tg_id = data.get('tg_id') # Приходит из Telegram Mini App WebAppInitData
    
    if not nickname or not tg_id:
        return jsonify({"success": False, "message": "Не указан никнейм или Telegram ID"}), 400

    # Проверка, занят ли никнейм
    if nickname in users_db:
        return jsonify({"success": False, "message": "Никнейм уже занят. Попробуйте войти."}), 409
    
    # Проверка, привязан ли TG ID к другому нику
    for user_nick, user_data in users_db.items():
        if user_data['tg_id'] == tg_id:
            return jsonify({"success": False, "message": f"Ваш аккаунт уже привязан к нику '{user_nick}'. Используйте вход."}), 409
            
    # Регистрация
    users_db[nickname] = {
        "tg_id": tg_id,
        "history": {} # {anime_id: last_episode_id}
    }
    save_users_db()
    
    session['tg_id'] = tg_id
    session['nickname'] = nickname
    return jsonify({"success": True, "message": "Регистрация успешна"}), 200

@app.route('/api/auth/login', methods=['POST'])
def login_user():
    """Обработка входа пользователя по никнейму и Telegram ID."""
    data = request.json
    nickname = data.get('nickname')
    tg_id = data.get('tg_id') # Приходит из Telegram Mini App WebAppInitData
    
    if not nickname or not tg_id:
        return jsonify({"success": False, "message": "Не указан никнейм или Telegram ID"}), 400

    if nickname in users_db:
        user_data = users_db[nickname]
        
        # Проверка совпадения Telegram ID (Ключевое требование: вход только с одного аккаунта)
        if user_data['tg_id'] == tg_id:
            session['tg_id'] = tg_id
            session['nickname'] = nickname
            return jsonify({"success": True, "message": "Вход успешен"}), 200
        else:
            return jsonify({"success": False, "message": "Неверный Telegram ID для этого никнейма. Вы можете войти только с аккаунта, который использовался при регистрации."}), 401
    else:
        return jsonify({"success": False, "message": "Никнейм не найден. Зарегистрируйтесь."}), 404

# ==============================================================================
# API ДЛЯ ФРОНТЕНДА
# ==============================================================================

def get_current_user_data(tg_id, nickname):
    """Получает данные текущего пользователя."""
    if nickname in users_db and users_db[nickname]['tg_id'] == tg_id:
        return users_db[nickname]
    return None

@app.route('/api/anime', methods=['GET'])
def get_anime_list():
    """Возвращает список аниме для страницы поиска."""
    # Возвращаем только необходимые данные
    simplified_list = []
    for id, data in anime_data.items():
        simplified_list.append({
            "id": id,
            "title": data['title_ru'].upper(),
            "poster_url": data['poster_url']
        })
    return jsonify(simplified_list)

@app.route('/api/anime/<anime_id>', methods=['GET'])
def get_anime_details(anime_id):
    """Возвращает полные детали аниме."""
    anime = anime_data.get(anime_id)
    if anime:
        return jsonify(anime)
    return jsonify({"message": "Аниме не найдено"}), 404

@app.route('/api/history/<anime_id>/<episode_id>', methods=['POST'])
def update_history(anime_id, episode_id):
    """Обновляет историю просмотров пользователя."""
    tg_id = session.get('tg_id')
    nickname = session.get('nickname')

    if not tg_id or not nickname:
        return jsonify({"success": False, "message": "Требуется аутентификация"}), 401

    user_data = get_current_user_data(tg_id, nickname)
    if not user_data:
        return jsonify({"success": False, "message": "Пользователь не найден"}), 404

    # Проверка существования аниме и серии
    anime = anime_data.get(anime_id)
    if not anime:
        return jsonify({"success": False, "message": "Аниме не найдено"}), 404
        
    found_episode = False
    for season in anime['seasons']:
        if any(ep['id'] == episode_id for ep in season['episodes']):
            found_episode = True
            break
            
    if not found_episode:
        return jsonify({"success": False, "message": "Серия не найдена"}), 404

    # Сохранение истории
    user_data['history'][anime_id] = episode_id
    save_users_db()
    
    return jsonify({"success": True, "message": "История обновлена"}), 200

@app.route('/api/history', methods=['GET'])
def get_history():
    """Возвращает историю просмотров пользователя."""
    tg_id = session.get('tg_id')
    nickname = session.get('nickname')
    
    if not tg_id or not nickname:
        return jsonify({"history": [], "message": "Требуется аутентификация"}), 200 # Возвращаем пустую историю, если не аутентифицирован

    user_data = get_current_user_data(tg_id, nickname)
    if not user_data:
        return jsonify({"history": [], "message": "Пользователь не найден"}), 404

    history_list = []
    for anime_id, episode_id in user_data['history'].items():
        anime = anime_data.get(anime_id)
        if anime:
            history_list.append({
                "anime_id": anime_id,
                "title": anime['title_ru'].upper(),
                "poster_url": anime['poster_url'],
                "last_watched_episode_id": episode_id
            })
            
    return jsonify({"history": history_list})

# ==============================================================================
# ГЛАВНЫЙ МАРШРУТ (РЕНДЕРИНГ ФРОНТЕНДА)
# ==============================================================================

@app.route('/')
def index():
    """Рендеринг основного HTML шаблона Mini App."""
    return render_template_string(FRONTEND_HTML, 
        content_block="main-app",
        base_url=APP_BASE_URL,
        telegram_link=SOCIAL_LINK_TELEGRAM,
        tiktok_link=SOCIAL_LINK_TIKTOK,
        home_text=CUSTOM_HOME_TEXT
    )

@app.errorhandler(404)
def page_not_found(e):
    """Обработчик страницы 404."""
    return render_template_string(
        FRONTEND_HTML, 
        content_block="error-404",
        error_code="404",
        error_title="СТРАНИЦА НЕ НАЙДЕНА",
        error_message="К сожалению, запрашиваемый вами контент не найден."
    ), 404

# ==============================================================================
# ФРОНТЕНД (HTML, CSS, JAVASCRIPT) - ВСТРОЕН В PYTHON-КОД
# ==============================================================================

FRONTEND_HTML = """
<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AnimeAxis TMA</title>
    <!-- Tailwind CSS (CDN) -->
    <script src="https://cdn.tailwindcss.com"></script>
    <!-- Font Awesome для иконок соцсетей и навигации -->
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.0.0-beta3/css/all.min.css">
    <script>
        tailwind.config = {
            theme: {
                extend: {
                    colors: {
                        'tma-dark': '#101010',
                        'tma-primary': '#FACC15', // Neon Yellow
                        'tma-secondary': '#333333',
                        'tma-text': '#FFFFFF',
                    },
                    fontFamily: {
                        sans: ['Inter', 'sans-serif'],
                    },
                    boxShadow: {
                        'neon': '0 0 10px #FACC15, 0 0 20px #FACC15',
                        'neon-sm': '0 0 5px #FACC15',
                    }
                }
            }
        }
    </script>
    <style>
        /* Общий стиль для всего приложения */
        body {
            font-family: 'Inter', sans-serif;
            background-color: #101010; /* tma-dark */
            color: #FFFFFF; /* tma-text */
            margin: 0;
            padding-bottom: 72px; /* Место для нижней навигации */
        }
        /* Стиль для кнопки с неоновым эффектом */
        .neon-button {
            transition: all 0.3s ease;
        }
        .neon-button:hover {
            transform: scale(1.03);
            box-shadow: 0 0 15px #FACC15;
        }
        /* Стиль для видеоплеера */
        .video-container {
            position: relative;
            width: 100%;
            padding-bottom: 56.25%; /* 16:9 Aspect Ratio */
            height: 0;
            overflow: hidden;
            margin-bottom: 20px;
        }
        .video-container iframe {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            border: 2px solid #FACC15;
            border-radius: 8px;
        }
        /* Стили для скроллбара (опционально, для красоты) */
        ::-webkit-scrollbar {
            width: 8px;
        }
        ::-webkit-scrollbar-thumb {
            background: #FACC15;
            border-radius: 4px;
        }
        ::-webkit-scrollbar-track {
            background: #333333;
        }
    </style>
</head>
<body class="min-h-screen">

    <!-- Главный контейнер Mini App -->
    <div id="app-container" class="max-w-xl mx-auto p-4">

        {% if content_block == "main-app" %}
            <!-- Блок для отображения основного контента Mini App -->
            <div id="tma-content"></div>
        {% elif content_block == "error-404" or content_block == "error-429" %}
            <!-- Блок для отображения страниц ошибок -->
            <div id="error-page" class="flex flex-col items-center justify-center min-h-screen text-center p-8 bg-tma-dark">
                <h1 class="text-9xl font-extrabold text-tma-primary shadow-neon-sm mb-4">{{ error_code }}</h1>
                <h2 class="text-4xl font-bold mb-4 text-tma-text">{{ error_title }}</h2>
                <p class="text-lg text-gray-400 mb-8">{{ error_message }}</p>
                <button onclick="window.location.href='/'" class="neon-button bg-tma-primary text-tma-dark font-bold py-3 px-8 rounded-lg shadow-neon">
                    НА ГЛАВНУЮ
                </button>
            </div>
        {% endif %}

    </div>

    <!-- Нижняя Навигация (Появляется после успешного входа) -->
    <div id="nav-bar" class="fixed bottom-0 left-0 right-0 max-w-xl mx-auto bg-tma-secondary/95 backdrop-blur-sm border-t border-tma-primary/50 shadow-neon-sm z-50 rounded-t-xl" style="display: none;">
        <div class="flex justify-around items-center h-16">
            <button class="nav-item flex flex-col items-center text-tma-text/70 hover:text-tma-primary transition-colors" onclick="navigate('home')">
                <i class="fas fa-home text-xl"></i>
                <span class="text-xs mt-1">ГЛАВНАЯ</span>
            </button>
            <button class="nav-item flex flex-col items-center text-tma-text/70 hover:text-tma-primary transition-colors" onclick="navigate('anime')">
                <i class="fas fa-search text-xl"></i>
                <span class="text-xs mt-1">ПОИСК АНИМЕ</span>
            </button>
            <button class="nav-item flex flex-col items-center text-tma-text/70 hover:text-tma-primary transition-colors" onclick="navigate('history')">
                <i class="fas fa-history text-xl"></i>
                <span class="text-xs mt-1">ИСТОРИЯ</span>
            </button>
        </div>
    </div>


    <script>
        // Инициализация Mini App
        const BACKEND_URL = "{{ base_url }}";
        const SOCIAL_TELEGRAM = "{{ telegram_link }}";
        const SOCIAL_TIKTOK = "{{ tiktok_link }}";
        const HOME_TEXT = "{{ home_text }}";
        const tg = window.Telegram.WebApp;
        
        let animeList = []; // Глобальный список аниме
        let animeDetailsCache = {}; // Кэш для деталей аниме

        // ==============================================================================
        // 1. УТИЛИТЫ
        // ==============================================================================
        
        function showMessage(message, type = 'success') {
            tg.showPopup({
                title: type === 'error' ? 'Ошибка' : 'Успех',
                message: message,
                buttons: [{ id: 'ok', type: 'default', text: 'OK' }]
            });
        }

        function getTgInitData() {
            try {
                // Извлекаем tg_id из WebAppInitData для аутентификации
                const initData = tg.initDataUnsafe;
                if (initData && initData.user) {
                    return initData.user.id.toString();
                }
            } catch (e) {
                console.error("Не удалось получить Telegram Init Data:", e);
            }
            // Заглушка для локального тестирования
            return 'dev_tg_id'; 
        }

        async function apiFetch(endpoint, method = 'GET', data = null) {
            try {
                const options = {
                    method: method,
                    headers: {
                        'Content-Type': 'application/json',
                    }
                };
                if (data) {
                    options.body = JSON.stringify(data);
                }

                const response = await fetch(BACKEND_URL + endpoint, options);
                
                // Обработка лимита запросов
                if (response.status === 429) {
                    tg.showAlert('Слишком много запросов. Пожалуйста, подождите 1 минуту.');
                    return { success: false, message: "Rate Limited" };
                }

                const json = await response.json();
                return json;
            } catch (error) {
                console.error('API Fetch Error:', error);
                tg.showAlert('Произошла ошибка сети или сервера.');
                return { success: false, message: "Network Error" };
            }
        }

        // ==============================================================================
        // 2. АУТЕНТИФИКАЦИЯ
        // ==============================================================================
        
        // Проверяем, есть ли никнейм в сессии (простая проверка)
        let isAuthenticated = false; 

        function renderAuthPage() {
            const content = document.getElementById('tma-content');
            content.innerHTML = `
                <div class="p-6 bg-tma-secondary rounded-xl shadow-xl border border-tma-primary/50">
                    <h1 class="text-3xl font-extrabold text-center mb-6 text-tma-primary shadow-neon-sm">ВХОД / РЕГИСТРАЦИЯ</h1>
                    <p class="text-center text-sm text-gray-400 mb-6">
                        Для сохранения истории просмотров требуется вход по никнейму.
                        <br>
                        **ВАШ Telegram ID будет привязан к этому никнейму.**
                    </p>

                    <div class="mb-4">
                        <label for="nicknameInput" class="block text-sm font-medium mb-2 text-tma-text">НИКНЕЙМ</label>
                        <input type="text" id="nicknameInput" placeholder="Введите ваш никнейм" 
                            class="w-full p-3 rounded-lg bg-tma-dark border border-tma-primary/50 focus:outline-none focus:ring-2 focus:ring-tma-primary text-tma-text placeholder-gray-500">
                    </div>

                    <button onclick="handleAuth('login')" class="w-full neon-button bg-tma-primary text-tma-dark font-bold py-3 rounded-lg mb-3">
                        ВОЙТИ
                    </button>
                    <button onclick="handleAuth('register')" class="w-full neon-button bg-tma-dark text-tma-primary border border-tma-primary font-bold py-3 rounded-lg">
                        ЗАРЕГИСТРИРОВАТЬСЯ
                    </button>
                </div>
            `;
            document.getElementById('nav-bar').style.display = 'none';
        }

        async function handleAuth(type) {
            const nickname = document.getElementById('nicknameInput').value.trim();
            const tgId = getTgInitData();

            if (!nickname) {
                showMessage("Введите никнейм.", "error");
                return;
            }
            
            const endpoint = `/api/auth/${type}`;
            const result = await apiFetch(endpoint, 'POST', { nickname, tg_id: tgId });

            if (result.success) {
                isAuthenticated = true;
                showMessage(result.message);
                // После успешной аутентификации перенаправляем на главную
                navigate('home');
            } else {
                showMessage(result.message, "error");
            }
        }

        // ==============================================================================
        // 3. РЕНДЕРИНГ СТРАНИЦ
        // ==============================================================================
        
        function navigate(page, params = {}) {
            let hash = `#${page}`;
            if (Object.keys(params).length > 0) {
                const queryString = Object.keys(params).map(key => `${key}=${params[key]}`).join('&');
                hash += `?${queryString}`;
            }
            window.location.hash = hash;
        }

        // --- 3.1 ГЛАВНАЯ СТРАНИЦА ---
        function renderHomePage() {
            if (!isAuthenticated) return renderAuthPage();
            document.getElementById('nav-bar').style.display = 'flex';
            
            const content = document.getElementById('tma-content');
            content.innerHTML = `
                <div class="text-center py-6">
                    <h1 class="text-5xl font-extrabold text-tma-primary shadow-neon-sm mb-10">ANIMEAXIS</h1>
                    
                    <div class="bg-tma-secondary p-6 rounded-xl mb-10 border border-tma-primary/50">
                        <h2 class="text-lg font-bold mb-4 tracking-widest">НАШИ СОЦИАЛЬНЫЕ СЕТИ</h2>
                        <div class="flex justify-center space-x-8">
                            <!-- Кнопка Telegram -->
                            <a href="${SOCIAL_TELEGRAM}" target="_blank" class="flex flex-col items-center group">
                                <i class="fab fa-telegram-plane text-5xl text-tma-primary neon-button rounded-full p-3 bg-tma-dark/50"></i>
                                <span class="text-sm mt-2 text-tma-text group-hover:text-tma-primary">TELEGRAM</span>
                            </a>
                            <!-- Кнопка TikTok -->
                            <a href="${SOCIAL_TIKTOK}" target="_blank" class="flex flex-col items-center group">
                                <i class="fab fa-tiktok text-5xl text-tma-primary neon-button rounded-full p-3 bg-tma-dark/50"></i>
                                <span class="text-sm mt-2 text-tma-text group-hover:text-tma-primary">TIKTOK</span>
                            </a>
                        </div>
                    </div>
                    
                    <p class="text-xl font-medium tracking-wide leading-relaxed p-6 rounded-lg bg-tma-primary/10 border border-tma-primary/50 text-tma-text">
                        ${HOME_TEXT}
                    </p>
                </div>
            `;
        }
        
        // --- 3.2 СТРАНИЦА ПОИСКА АНИМЕ ---
        async function renderAnimePage() {
            if (!isAuthenticated) return renderAuthPage();
            document.getElementById('nav-bar').style.display = 'flex';
            
            const content = document.getElementById('tma-content');
            content.innerHTML = `
                <h1 class="text-3xl font-extrabold text-center mb-6 tracking-widest">АНИМЕ</h1>
                <input type="search" id="animeSearchInput" oninput="filterAnime()" placeholder="ПОИСК АНИМЕ ПО НАЗВАНИЮ..." 
                    class="w-full p-3 rounded-lg bg-tma-secondary border border-tma-primary/50 focus:outline-none focus:ring-2 focus:ring-tma-primary text-tma-text placeholder-gray-500 mb-6">
                
                <div id="animeGrid" class="grid grid-cols-2 sm:grid-cols-3 gap-4">
                    <!-- Постеры будут здесь -->
                </div>
            `;

            // Загрузка списка аниме
            if (animeList.length === 0) {
                const data = await apiFetch('/api/anime');
                if (data && Array.isArray(data)) {
                    animeList = data;
                }
            }
            displayAnimeList(animeList);
        }

        function displayAnimeList(list) {
            const grid = document.getElementById('animeGrid');
            grid.innerHTML = list.map(anime => `
                <div class="cursor-pointer neon-button bg-tma-secondary p-2 rounded-lg" onclick="navigate('details', {id: '${anime.id}'})">
                    <img src="${anime.poster_url}" onerror="this.onerror=null;this.src='https://placehold.co/400x560/000000/FACC15?text=NO%20POSTER'" 
                        alt="${anime.title}" class="w-full h-auto rounded-md object-cover border border-tma-primary/30">
                    <p class="text-sm font-bold text-center mt-2 h-10 overflow-hidden">${anime.title}</p>
                </div>
            `).join('');
        }

        function filterAnime() {
            const input = document.getElementById('animeSearchInput').value.toLowerCase();
            const filteredList = animeList.filter(anime => anime.title.toLowerCase().includes(input));
            displayAnimeList(filteredList);
        }

        // --- 3.3 СТРАНИЦА ДЕТАЛЕЙ / ПРОСМОТРА ---
        async function renderDetailsPage(animeId, episodeId) {
            if (!isAuthenticated) return renderAuthPage();
            document.getElementById('nav-bar').style.display = 'flex';

            let anime = animeDetailsCache[animeId];
            if (!anime) {
                anime = await apiFetch(`/api/anime/${animeId}`);
                if (!anime || !anime.title_ru) {
                    return navigate('404');
                }
                animeDetailsCache[animeId] = anime;
            }
            
            // Находим эпизод по умолчанию или запрошенный
            let targetEpisode = null;
            let videoUrl = '';
            
            // Если episodeId не указан, пытаемся найти последний просмотренный
            if (!episodeId) {
                const historyData = await apiFetch('/api/history');
                const lastWatchedId = historyData.history.find(h => h.anime_id === animeId)?.last_watched_episode_id;
                episodeId = lastWatchedId;
            }
            
            // Ищем эпизод
            let allEpisodes = [];
            for (const season of anime.seasons) {
                allEpisodes = allEpisodes.concat(season.episodes);
            }
            targetEpisode = allEpisodes.find(ep => ep.id === episodeId) || allEpisodes[0];

            if (targetEpisode) {
                videoUrl = targetEpisode.video_url;
                episodeId = targetEpisode.id;
            } else {
                // Если нет серий вообще (случай ошибки данных)
                videoUrl = 'https://www.youtube.com/embed/dQw4w9WgXcQ';
                episodeId = 'error';
            }
            
            const currentIndex = allEpisodes.findIndex(ep => ep.id === episodeId);
            const prevEpisode = currentIndex > 0 ? allEpisodes[currentIndex - 1] : null;
            const nextEpisode = currentIndex < allEpisodes.length - 1 ? allEpisodes[currentIndex + 1] : null;
            
            const currentTitle = targetEpisode ? targetEpisode.title : 'Неизвестная серия';
            
            const content = document.getElementById('tma-content');
            content.innerHTML = `
                <div class="flex flex-col items-center mb-6">
                    <h1 class="text-3xl md:text-4xl font-extrabold text-center leading-tight mb-4 text-tma-primary/90 shadow-neon-sm uppercase" 
                        style="white-space: pre-wrap;">
                        ${anime.title_ru.toUpperCase()}
                    </h1>
                    <p class="text-lg font-semibold text-tma-text/80 text-center mb-4">${currentTitle}</p>
                </div>

                <!-- Видео Плеер -->
                <div class="video-container">
                    <iframe src="${videoUrl}?autoplay=1" allow="autoplay; encrypted-media; fullscreen" frameborder="0" allowfullscreen></iframe>
                </div>

                <!-- Навигация по сериям -->
                <div class="flex justify-between items-center mb-6 space-x-3">
                    <button onclick="navigate('details', {id: '${animeId}', episode: '${prevEpisode ? prevEpisode.id : episodeId}'})" 
                            ${!prevEpisode ? 'disabled' : ''}
                            class="flex-1 neon-button bg-tma-secondary text-tma-text font-bold py-3 px-2 rounded-lg transition-opacity ${!prevEpisode ? 'opacity-30 cursor-not-allowed' : 'hover:bg-tma-primary hover:text-tma-dark'}">
                        <i class="fas fa-angle-left mr-2"></i> ПРЕД.
                    </button>
                    
                    <button onclick="navigate('episodes', {id: '${animeId}'})" 
                            class="flex-1 neon-button bg-tma-primary text-tma-dark font-bold py-3 px-2 rounded-lg hover:shadow-neon-sm">
                        ВСЕ СЕРИИ
                    </button>

                    <button onclick="navigate('details', {id: '${animeId}', episode: '${nextEpisode ? nextEpisode.id : episodeId}'})" 
                            ${!nextEpisode ? 'disabled' : ''}
                            class="flex-1 neon-button bg-tma-secondary text-tma-text font-bold py-3 px-2 rounded-lg transition-opacity ${!nextEpisode ? 'opacity-30 cursor-not-allowed' : 'hover:bg-tma-primary hover:text-tma-dark'}">
                        СЛЕД. <i class="fas fa-angle-right ml-2"></i>
                    </button>
                </div>

                <!-- Описание Аниме -->
                <div class="p-4 bg-tma-secondary rounded-xl border border-tma-primary/50">
                    <h3 class="text-lg font-bold mb-2 text-tma-primary">ОПИСАНИЕ</h3>
                    <p class="text-sm text-tma-text/80 leading-relaxed">${anime.description}</p>
                    <div class="mt-4 flex justify-between text-xs font-semibold text-tma-text">
                        <span>СТАТУС: <span class="text-tma-primary">${anime.status}</span></span>
                        <span>РЕЙТИНГ: <span class="text-tma-primary">${anime.rating}</span></span>
                    </div>
                </div>
            `;
            
            // Сохраняем историю просмотров
            if (episodeId && episodeId !== 'error') {
                apiFetch(`/api/history/${animeId}/${episodeId}`, 'POST');
            }
        }

        // --- 3.4 СТРАНИЦА ВСЕХ СЕРИЙ ---
        async function renderAllEpisodesPage(animeId) {
            if (!isAuthenticated) return renderAuthPage();
            document.getElementById('nav-bar').style.display = 'flex';
            
            let anime = animeDetailsCache[animeId];
            if (!anime) {
                anime = await apiFetch(`/api/anime/${animeId}`);
                if (!anime || !anime.title_ru) return navigate('404');
                animeDetailsCache[animeId] = anime;
            }
            
            const content = document.getElementById('tma-content');
            
            let seasonsHtml = '';
            anime.seasons.forEach(season => {
                const episodesHtml = season.episodes.map(ep => `
                    <button onclick="navigate('details', {id: '${animeId}', episode: '${ep.id}'})"
                            class="w-full text-left neon-button bg-tma-secondary text-tma-text py-3 px-4 rounded-lg mb-2 border border-tma-primary/30 hover:bg-tma-primary/20 transition-all">
                        <span class="font-bold text-tma-primary">${ep.id.toUpperCase()}</span>: ${ep.title}
                    </button>
                `).join('');
                
                seasonsHtml += `
                    <div class="mb-8">
                        <h3 class="text-xl font-bold mb-4 text-tma-primary tracking-wider">${season.name.toUpperCase()}</h3>
                        <div class="flex flex-col">
                            ${episodesHtml}
                        </div>
                    </div>
                `;
            });

            content.innerHTML = `
                <div class="flex items-start mb-6 bg-tma-secondary p-4 rounded-xl border border-tma-primary/50">
                    <img src="${anime.poster_url}" alt="${anime.title_ru}" 
                        class="w-24 h-auto rounded-md object-cover mr-4 border-2 border-tma-primary/50">
                    <div class="flex-1">
                        <h1 class="text-2xl font-extrabold leading-snug uppercase text-tma-primary">${anime.title_ru}</h1>
                        <p class="text-sm text-gray-400 mt-1">${anime.status} • ${anime.rating}</p>
                    </div>
                </div>

                <!-- Список Сезонов и Серий -->
                ${seasonsHtml}

                <!-- Описание Аниме внизу -->
                <div class="p-4 bg-tma-secondary rounded-xl border border-tma-primary/50 mt-4">
                    <h3 class="text-lg font-bold mb-2 text-tma-primary">ОПИСАНИЕ СЕРИАЛА</h3>
                    <p class="text-sm text-tma-text/80 leading-relaxed">${anime.description}</p>
                </div>
            `;
        }

        // --- 3.5 СТРАНИЦА ИСТОРИИ ПРОСМОТРОВ ---
        async function renderHistoryPage() {
            if (!isAuthenticated) return renderAuthPage();
            document.getElementById('nav-bar').style.display = 'flex';
            
            const content = document.getElementById('tma-content');
            content.innerHTML = `
                <h1 class="text-3xl font-extrabold text-center mb-6 tracking-widest">ИСТОРИЯ ПРОСМОТРОВ</h1>
                <div id="historyList" class="flex flex-col space-y-4">
                    <!-- Элементы истории будут здесь -->
                    <p id="loadingHistory" class="text-center text-tma-primary">Загрузка...</p>
                </div>
            `;
            
            const historyListDiv = document.getElementById('historyList');
            
            const history = await apiFetch('/api/history');

            document.getElementById('loadingHistory').style.display = 'none';

            if (history.history && history.history.length > 0) {
                historyListDiv.innerHTML = history.history.map(item => `
                    <div class="flex items-center bg-tma-secondary p-3 rounded-xl neon-button cursor-pointer border border-tma-primary/30"
                         onclick="navigate('details', {id: '${item.anime_id}', episode: '${item.last_watched_episode_id}'})">
                        <img src="${item.poster_url}" onerror="this.onerror=null;this.src='https://placehold.co/100x140/000000/FACC15?text=Poster'" 
                            alt="${item.title}" class="w-16 h-20 object-cover rounded-md mr-4">
                        <div class="flex-1">
                            <p class="text-lg font-bold text-tma-primary/90">${item.title}</p>
                            <p class="text-sm text-gray-400">Последняя серия: ${item.last_watched_episode_id.toUpperCase()}</p>
                            <span class="text-xs text-tma-primary/70 mt-1 block">ПРОДОЛЖИТЬ ПРОСМОТР</span>
                        </div>
                    </div>
                `).join('');
            } else {
                historyListDiv.innerHTML = '<p class="text-center text-gray-500 p-8">Ваша история просмотров пуста.</p>';
            }
        }
        
        // --- 3.6 404/ОШИБКА ---
        function renderNotFoundPage() {
            document.getElementById('nav-bar').style.display = 'none';
            const content = document.getElementById('tma-content');
             content.innerHTML = `
                <div class="flex flex-col items-center justify-center text-center p-8 bg-tma-dark min-h-screen">
                    <h1 class="text-9xl font-extrabold text-tma-primary shadow-neon-sm mb-4">404</h1>
                    <h2 class="text-4xl font-bold mb-4 text-tma-text">ОШИБКА: КОНТЕНТ НЕ НАЙДЕН</h2>
                    <p class="text-lg text-gray-400 mb-8">К сожалению, запрашиваемый вами контент не существует или был удален.</p>
                    <button onclick="navigate('home')" class="neon-button bg-tma-primary text-tma-dark font-bold py-3 px-8 rounded-lg shadow-neon">
                        НА ГЛАВНУЮ
                    </button>
                </div>
            `;
        }


        // ==============================================================================
        // 4. МАРШРУТИЗАЦИЯ (РОУТЕР)
        // ==============================================================================
        
        function router() {
            const hash = window.location.hash.slice(1) || 'home';
            const [page, queryString] = hash.split('?');
            const params = {};
            if (queryString) {
                queryString.split('&').forEach(pair => {
                    const [key, value] = pair.split('=');
                    params[key] = decodeURIComponent(value);
                });
            }

            switch(page) {
                case 'home':
                    renderHomePage();
                    break;
                case 'anime':
                    renderAnimePage();
                    break;
                case 'history':
                    renderHistoryPage();
                    break;
                case 'details':
                    if (params.id) {
                        renderDetailsPage(params.id, params.episode);
                    } else {
                        renderNotFoundPage();
                    }
                    break;
                case 'episodes':
                    if (params.id) {
                        renderAllEpisodesPage(params.id);
                    } else {
                        renderNotFoundPage();
                    }
                    break;
                default:
                    renderNotFoundPage();
                    break;
            }
            // Скрываем / показываем главную кнопку Telegram
            if (page === 'home' && isAuthenticated) {
                tg.MainButton.hide();
            } else {
                // Пример: Кнопка "Назад" для всех страниц кроме главной
                if (page !== 'home' && isAuthenticated) {
                    tg.MainButton.setText('НАЗАД').show().onClick(() => window.history.back());
                } else {
                     tg.MainButton.hide();
                }
            }
        }

        // ==============================================================================
        // ИНИЦИАЛИЗАЦИЯ
        // ==============================================================================

        window.onload = function() {
            // Простая проверка аутентификации на основе наличия сессии (в реальном приложении нужна более надежная проверка)
            // Здесь мы полагаемся на бэкенд, но для быстрой загрузки фронтенда
            // просто показываем страницу авторизации, если нет никнейма в сессии.
            
            // Внимание: Mini App должен быть инициализирован
            tg.ready();
            tg.expand();
            tg.setHeaderColor('#101010'); // tma-dark

            // Устанавливаем обработчик для роутера
            window.addEventListener('hashchange', router);
            
            // Имитация проверки аутентификации (проверяем, есть ли куки)
            // В production режиме Flask устанавливает сессионные куки.
            // Здесь мы полагаемся на то, что если есть куки, пользователь, вероятно, вошел.
            // При первой загрузке просто показываем Home (который сам проверяет сессию)
            isAuthenticated = document.cookie.includes('session'); // Очень грубая проверка
            
            router();
        };

    </script>
</body>
</html>
"""

if __name__ == '__main__':
    # Включение логирования для отладки
    # Убирать при продакшене
    app.logger.setLevel('DEBUG')
    print("Flask Server running at http://127.0.0.1:5000")
    app.run(debug=True, host='0.0.0.0', port=5000)