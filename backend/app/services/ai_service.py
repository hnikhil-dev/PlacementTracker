import json
import random
import logging
import urllib.parse
import requests
from app.config import GEMINI_API_KEY

logger = logging.getLogger("placement-tracker.ai")

MODELS = [
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-flash-latest",
    "gemini-pro-latest",
]


def clean_json_text(raw_text: str) -> str:
    if not raw_text:
        return ""
    cleaned = raw_text.replace("```json", "").replace("```JSON", "").replace("```", "").strip()

    start_bracket = cleaned.find("[")
    end_bracket = cleaned.rfind("]")
    if start_bracket != -1 and end_bracket > start_bracket:
        return cleaned[start_bracket:end_bracket + 1]

    start_brace = cleaned.find("{")
    end_brace = cleaned.rfind("}")
    if start_brace != -1 and end_brace > start_brace:
        return cleaned[start_brace:end_brace + 1]

    return cleaned


def call_gemini(prompt: str) -> str | None:
    if not GEMINI_API_KEY:
        logger.warning("GEMINI_API_KEY is not set.")
        return None

    headers = {"Content-Type": "application/json"}
    payload = {"contents": [{"parts": [{"text": prompt}]}]}

    for model in MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_API_KEY}"
        logger.info("Calling Gemini API with model: %s", model)
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=10)
            if resp.status_code == 200:
                data = resp.json()
                candidates = data.get("candidates", [])
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    if parts and "text" in parts[0]:
                        logger.info("Gemini API call succeeded with model: %s", model)
                        return parts[0]["text"]
            else:
                logger.warning("Gemini model %s returned status %s", model, resp.status_code)
                if resp.status_code in (400, 401, 403) and ("API_KEY_INVALID" in resp.text or "PERMISSION_DENIED" in resp.text):
                    logger.warning("Gemini API key invalid/unauthorized. Switching to offline fallback.")
                    break
        except Exception as e:
            logger.warning("Gemini model %s call failed: %s", model, e)

    return None


def generate_quiz(skill: str) -> list[dict]:
    logger.info("Generating MCQs for skill: %s", skill)
    prompt = (
        f"Act as a Technical Interviewer. Generate 5 multiple-choice questions (MCQ) for the skill '{skill}'.\n\n"
        "STRICT OUTPUT RULES:\n"
        "1. Return ONLY a valid JSON array.\n"
        "2. Do NOT use markdown code blocks (no ```json).\n"
        '3. Format: [{"question": "...", "options": ["A","B","C","D"], "correctIndex": 0}]\n'
        "4. Make questions progressively harder (1=easy, 5=very hard)."
    )

    raw_response = call_gemini(prompt)
    if raw_response:
        try:
            cleaned = clean_json_text(raw_response)
            parsed = json.loads(cleaned)
            if isinstance(parsed, list) and len(parsed) == 5:
                return parsed
        except Exception as e:
            logger.error("Failed to parse Gemini quiz JSON: %s", e)

    logger.warning("Serving randomized offline quiz for skill: %s", skill)
    return get_emergency_quiz(skill)


def get_feedback(skill: str, score: int, total: int = 5) -> str:
    pct = round((score / total) * 100) if total > 0 else 0
    prompt = (
        f"A student scored {score} out of {total} ({pct}%) on a {skill} quiz.\n"
        f"Write 3 sentences of personalized feedback:\n"
        f"1. Acknowledge their performance.\n"
        f"2. Identify the most important concept they should study in {skill}.\n"
        f"3. Suggest ONE free resource (YouTube channel, official docs, or website) to improve.\n"
        f"Keep it encouraging and concise. Return plain text only."
    )

    raw = call_gemini(prompt)
    if raw and raw.strip():
        return raw.strip()

    if pct >= 80:
        return (
            f"Great job on your {skill} assessment! Scoring {score}/{total} demonstrates strong practical readiness. "
            f"Deepen your edge by reviewing system internals and real-world edge cases in {skill}. "
            f"Explore official documentation and build a mini-project to showcase during technical interviews."
        )
    return (
        f"You scored {score}/{total} on {skill} — keep going! "
        f"Focus on core fundamentals, data flow, and common interview patterns in {skill}. "
        f"FreeCodeCamp and official {skill} docs are great free resources before your next attempt."
    )


def get_skill_gap_plan(user_skills: list[str], target_role: str, required_skills: list[str]) -> dict:
    user_skills_lower = [s.lower().strip() for s in (user_skills or [])]
    missing_skills = [
        req for req in (required_skills or [])
        if req.lower().strip() not in user_skills_lower
    ]

    if not missing_skills:
        return {
            "gapSkills": [],
            "plan": {
                "summary": "You already have all the required skills for this role!",
                "weeks": [],
                "tip": "Focus on building advanced projects and practicing mock interviews."
            }
        }

    user_skills_text = ", ".join(user_skills) if user_skills else "no skills listed yet"
    missing_skills_text = ", ".join(missing_skills)
    role_text = target_role or "Software Engineer"

    prompt = (
        f"A student wants to become a {role_text}.\n"
        f"They have: {user_skills_text}.\n"
        f"They are missing: {missing_skills_text}.\n\n"
        "Create a concise 30-day learning plan in JSON format:\n"
        "{\n"
        '  "summary": "one sentence overview",\n'
        '  "weeks": [\n'
        '    { "week": 1, "focus": "skill name", "goal": "what to achieve", "resource": "https://example.com/..." }\n'
        "  ],\n"
        '  "tip": "one motivational tip"\n'
        "}\n"
        "Return ONLY valid JSON with real https:// URLs."
    )

    raw = call_gemini(prompt)
    if raw:
        try:
            cleaned = clean_json_text(raw)
            plan = json.loads(cleaned)
            return {"gapSkills": missing_skills, "plan": plan}
        except Exception as e:
            logger.error("Failed to parse Gemini skill gap plan: %s", e)

    fallback_weeks = []
    for i in range(min(len(missing_skills), 4)):
        sk = missing_skills[i]
        encoded = urllib.parse.quote_plus(f"{sk} crash course")
        fallback_weeks.append({
            "week": i + 1,
            "focus": sk,
            "goal": f"Complete core concepts of {sk}, build 1 hands-on mini-project, and pass the skill quiz",
            "resource": f"https://www.youtube.com/results?search_query={encoded}"
        })

    return {
        "gapSkills": missing_skills,
        "plan": {
            "summary": f"You need to build competency in {len(missing_skills)} skill(s) to qualify for {role_text}.",
            "weeks": fallback_weeks,
            "tip": "Consistency beats intensity: 1 focused hour daily prepares you for technical interviews!"
        }
    }


def _shuffle_question(q: dict) -> dict:
    """Return a copy of a question with shuffled options and updated correctIndex."""
    opts = list(q["options"])
    correct_text = opts[q["correctIndex"]]
    random.shuffle(opts)
    return {
        "question": q["question"],
        "options": opts,
        "correctIndex": opts.index(correct_text),
    }


OFFLINE_QUESTION_BANKS: dict[str, list[dict]] = {
    "python": [
        {"question": "Which of the following is a mutable data type in Python?", "options": ["tuple", "list", "str", "int"], "correctIndex": 1},
        {"question": "What is the time complexity of looking up a key in a Python dict on average?", "options": ["O(1)", "O(log n)", "O(n)", "O(n log n)"], "correctIndex": 0},
        {"question": "What does the 'with' statement ensure when opening files in Python?", "options": ["Automatic resource cleanup", "Faster disk reads", "Multi-threaded locks", "Bytecode caching"], "correctIndex": 0},
        {"question": "Which keyword is used to create a generator function in Python?", "options": ["return", "yield", "async", "generate"], "correctIndex": 1},
        {"question": "What does '*args' allow a Python function to accept?", "options": ["Variable number of positional arguments", "Only keyword arguments", "Only list arguments", "Type annotations"], "correctIndex": 0},
        {"question": "How do you create a virtual environment using standard Python?", "options": ["python -m venv .venv", "pip create venv", "python venv init", "pipenv --sys"], "correctIndex": 0},
        {"question": "Which dunder method makes an object callable like a function?", "options": ["__init__", "__call__", "__repr__", "__iter__"], "correctIndex": 1},
    ],
    "java": [
        {"question": "Which of the following is NOT a primitive data type in Java?", "options": ["int", "double", "String", "boolean"], "correctIndex": 2},
        {"question": "Which class is the root superclass of all classes in Java?", "options": ["String", "Object", "Class", "System"], "correctIndex": 1},
        {"question": "Which keyword prevents a method from being overridden in subclasses?", "options": ["static", "final", "abstract", "private"], "correctIndex": 1},
        {"question": "Which collection class does NOT allow duplicate elements?", "options": ["ArrayList", "LinkedList", "HashSet", "Vector"], "correctIndex": 2},
        {"question": "What is the difference between '==' and '.equals()' for Strings in Java?", "options": ["'==' compares references, .equals() compares content", "Both compare content", "'==' is faster for content", ".equals() compares memory addresses"], "correctIndex": 0},
        {"question": "Which keyword is used to inherit a class in Java?", "options": ["implements", "extends", "inherits", "super"], "correctIndex": 1},
    ],
    "javascript": [
        {"question": "Which keywords declare block-scoped variables in JavaScript?", "options": ["var", "let and const", "global", "def"], "correctIndex": 1},
        {"question": "What is the result of 'typeof null' in JavaScript?", "options": ["null", "undefined", "object", "string"], "correctIndex": 2},
        {"question": "Which method returns a new array without mutating the original array?", "options": ["push()", "splice()", "map()", "sort()"], "correctIndex": 2},
        {"question": "What does 'Promise.all()' do if one promise rejects?", "options": ["Immediately rejects with that error", "Waits and returns partial results", "Retries failed promise", "Ignores rejection"], "correctIndex": 0},
        {"question": "What is the purpose of '===' compared to '==' in JavaScript?", "options": ["Strict equality without type coercion", "Checks object deep equality", "Assigns a constant", "Checks async resolution"], "correctIndex": 0},
        {"question": "Which event loop queue has higher priority in browsers?", "options": ["Microtask queue (Promises)", "Macrotask queue (setTimeout)", "Render queue", "XHR queue"], "correctIndex": 0},
    ],
    "typescript": [
        {"question": "How do you define an optional property in a TypeScript interface?", "options": ["propName!", "propName?", "propName*", "propName:optional"], "correctIndex": 1},
        {"question": "Which TypeScript type is safer than 'any' because it requires type narrowing before use?", "options": ["unknown", "never", "object", "void"], "correctIndex": 0},
        {"question": "What does the 'readonly' modifier do on an interface property?", "options": ["Prevents reassignment after initialization", "Makes it private at runtime", "Converts it to a string", "Deletes it during compile"], "correctIndex": 0},
        {"question": "Which utility type constructs a type with all properties of T set to optional?", "options": ["Required<T>", "Partial<T>", "Pick<T, K>", "Omit<T, K>"], "correctIndex": 1},
        {"question": "What does the TypeScript compiler emit for browsers?", "options": ["Standard JavaScript", "JVM Bytecode", "WebAssembly only", "Machine code"], "correctIndex": 0},
    ],
    "react": [
        {"question": "What is the Virtual DOM in React?", "options": ["An in-memory lightweight representation of the real DOM", "A browser plugin", "A SQL cache", "A CSS preprocessor"], "correctIndex": 0},
        {"question": "Which hook is used to perform side effects like API calls in functional components?", "options": ["useState", "useEffect", "useRef", "useMemo"], "correctIndex": 1},
        {"question": "Why should list items in React have a stable 'key' prop?", "options": ["Helps React identify which items changed, added, or removed", "Required for CSS styling", "Prevents CORS errors", "Enables Redux"], "correctIndex": 0},
        {"question": "How do you pass data from a parent component to a child component?", "options": ["Props", "LocalStorage", "Refs", "Mutations"], "correctIndex": 0},
        {"question": "Which hook persists a mutable value across renders without causing re-renders?", "options": ["useState", "useRef", "useReducer", "useEffect"], "correctIndex": 1},
    ],
    "node": [
        {"question": "How does Node.js handle concurrent I/O operations?", "options": ["Single-threaded non-blocking Event Loop", "One OS thread per HTTP request", "Blocking synchronous sockets", "Browser worker tabs"], "correctIndex": 0},
        {"question": "Which core module creates an HTTP server in Node.js?", "options": ["fs", "path", "http", "os"], "correctIndex": 2},
        {"question": "Which middleware pattern is used in Express.js to pass control to the next handler?", "options": ["next()", "continue()", "yield()", "emit()"], "correctIndex": 0},
        {"question": "What is package-lock.json used for?", "options": ["Locking exact dependency tree versions for reproducible installs", "Encrypting source files", "Storing database passwords", "Configuring TypeScript"], "correctIndex": 0},
        {"question": "Which built-in global allows reading environment variables in Node.js?", "options": ["process.env", "window.env", "system.config", "node.vars"], "correctIndex": 0},
    ],
    "sql": [
        {"question": "Which SQL clause filters groups created by GROUP BY?", "options": ["WHERE", "HAVING", "ORDER BY", "DISTINCT"], "correctIndex": 1},
        {"question": "Which JOIN returns all rows from the left table and matched rows from the right?", "options": ["INNER JOIN", "LEFT JOIN", "RIGHT JOIN", "CROSS JOIN"], "correctIndex": 1},
        {"question": "What is a Foreign Key constraint?", "options": ["Enforces referential integrity between two tables", "Encrypts a column", "Auto-increments IDs", "Allows duplicate primary keys"], "correctIndex": 0},
        {"question": "What does a B-Tree index primarily speed up in PostgreSQL?", "options": ["WHERE / JOIN lookups and sorting", "INSERT throughput", "Disk compression", "Schema backups"], "correctIndex": 0},
        {"question": "Which SQL command removes all rows from a table without logging individual row deletes?", "options": ["TRUNCATE", "DROP", "ALTER", "SELECT"], "correctIndex": 0},
        {"question": "What does 'SELECT ... FOR UPDATE' do inside a PostgreSQL transaction?", "options": ["Locks selected rows until transaction commits/rolls back", "Updates all rows immediately", "Deletes stale rows", "Bypasses indexes"], "correctIndex": 0},
    ],
    "html": [
        {"question": "Which semantic HTML5 tag represents self-contained content like a blog post or card?", "options": ["<article>", "<div>", "<span>", "<break>"], "correctIndex": 0},
        {"question": "Which attribute provides alternative text for screen readers on <img>?", "options": ["alt", "title", "src", "role"], "correctIndex": 0},
        {"question": "Which input type validates an email format natively in HTML5?", "options": ["type='email'", "type='text'", "type='mail'", "type='validate'"], "correctIndex": 0},
        {"question": "Where should <meta charset='UTF-8'> be placed?", "options": ["Inside <head>", "Inside <footer>", "After </html>", "Inside <script>"], "correctIndex": 0},
        {"question": "Which tag creates an accessible label bound to a form control?", "options": ["<label for='id'>", "<caption for='id'>", "<span name='id'>", "<legend>"], "correctIndex": 0},
    ],
    "css": [
        {"question": "Which CSS layout module excels at two-dimensional rows AND columns?", "options": ["CSS Grid", "Flexbox", "Float", "Inline-block"], "correctIndex": 0},
        {"question": "What does 'box-sizing: border-box' do?", "options": ["Includes padding and border within the element's stated width/height", "Removes borders", "Doubles margin", "Hides overflow"], "correctIndex": 0},
        {"question": "Which selector has the highest specificity among these?", "options": ["#header", ".nav-item", "div p", "*"], "correctIndex": 0},
        {"question": "Which Flexbox property aligns items along the cross axis?", "options": ["align-items", "justify-content", "flex-direction", "order"], "correctIndex": 0},
        {"question": "What do CSS custom properties (--primary) allow?", "options": ["Reusable theme variables changeable via JS/dark mode", "SQL queries in CSS", "Faster PNG loading", "Server-side rendering"], "correctIndex": 0},
    ],
    "docker": [
        {"question": "What is the difference between a Docker image and a container?", "options": ["An image is a read-only template; a container is a running instance", "They are identical", "A container builds an image", "Images only run on Windows"], "correctIndex": 0},
        {"question": "Which Dockerfile instruction runs commands during image build time?", "options": ["RUN", "CMD", "EXPOSE", "LABEL"], "correctIndex": 0},
        {"question": "Which command lists all running containers?", "options": ["docker ps", "docker images", "docker build", "docker inspect-all"], "correctIndex": 0},
        {"question": "What is a .dockerignore file used for?", "options": ["Excluding local secrets/caches from the build context", "Stopping running containers", "Opening firewall ports", "Encrypting volumes"], "correctIndex": 0},
        {"question": "Why are multi-stage Docker builds used in production?", "options": ["To reduce final image size by excluding build tools", "To run multiple databases", "To disable caching", "To skip EXPOSE"], "correctIndex": 0},
    ],
    "git": [
        {"question": "Which command creates and switches to a new branch in modern Git?", "options": ["git checkout -b feat", "git commit -b feat", "git push feat", "git init feat"], "correctIndex": 0},
        {"question": "What does 'git status' show?", "options": ["Modified, staged, and untracked files in working tree", "Remote repository stars", "CPU usage", "Commit hashes of all forks"], "correctIndex": 0},
        {"question": "What is the safest way to undo a pushed commit on a shared branch?", "options": ["git revert <commit>", "git reset --hard HEAD~1 && git push --force", "Delete .git folder", "git clean -fd"], "correctIndex": 0},
        {"question": "What does 'git stash' do?", "options": ["Temporarily shelves uncommitted changes", "Deletes all branches", "Merges origin/main", "Publishes tags"], "correctIndex": 0},
        {"question": "Which file tells Git which paths should not be tracked?", "options": [".gitignore", ".gitconfig", "README.md", ".env"], "correctIndex": 0},
    ],
    "linux": [
        {"question": "Which command changes file permissions in Linux?", "options": ["chmod", "chown", "grep", "ls -a"], "correctIndex": 0},
        {"question": "What does 'ps aux | grep python' do?", "options": ["Lists running processes and filters for python", "Installs python packages", "Deletes python files", "Compiles C code"], "correctIndex": 0},
        {"question": "Which permission bits correspond to rwxr-xr--?", "options": ["754", "644", "777", "700"], "correctIndex": 0},
        {"question": "Which command shows real-time CPU and memory usage by process?", "options": ["top / htop", "cat /proc", "mkdir", "touch"], "correctIndex": 0},
        {"question": "What does 'systemctl restart nginx' do?", "options": ["Restarts the Nginx systemd service", "Installs Nginx", "Edits nginx.conf", "Clears browser cache"], "correctIndex": 0},
    ],
    "cpp": [
        {"question": "Which C++ smart pointer enforces sole ownership of a dynamically allocated object?", "options": ["std::unique_ptr", "std::shared_ptr", "std::weak_ptr", "raw pointer"], "correctIndex": 0},
        {"question": "What is RAII in C++?", "options": ["Resource acquisition tied to object lifetime/destructor", "Random array indexing", "Runtime inheritance", "Recursive inline algorithm"], "correctIndex": 0},
        {"question": "What does the 'virtual' keyword enable on a base class method?", "options": ["Runtime polymorphism (dynamic dispatch)", "Compile-time constants", "Thread safety", "Automatic serialization"], "correctIndex": 0},
        {"question": "What is the average time complexity of std::unordered_map lookup?", "options": ["O(1)", "O(log n)", "O(n)", "O(n^2)"], "correctIndex": 0},
        {"question": "Which STL container guarantees sorted unique elements?", "options": ["std::set", "std::vector", "std::deque", "std::unordered_multiset"], "correctIndex": 0},
    ],
    "dsa": [
        {"question": "Which data structure operates on FIFO (First-In, First-Out)?", "options": ["Queue", "Stack", "Binary Heap", "Hash Table"], "correctIndex": 0},
        {"question": "What is the worst-case time complexity of Binary Search on a sorted array?", "options": ["O(log n)", "O(n)", "O(1)", "O(n log n)"], "correctIndex": 0},
        {"question": "Which graph traversal uses a Queue to find shortest paths in unweighted graphs?", "options": ["Breadth-First Search (BFS)", "Depth-First Search (DFS)", "Kruskal's", "Topological Sort"], "correctIndex": 0},
        {"question": "What is the worst-case time complexity of QuickSort?", "options": ["O(n^2)", "O(n log n)", "O(n)", "O(log n)"], "correctIndex": 0},
        {"question": "Which data structure is used to detect cycles or handle function call stacks?", "options": ["Stack", "Queue", "Trie", "Bloom Filter"], "correctIndex": 0},
    ],
    "cloud": [
        {"question": "Which AWS service provides scalable object storage (like resumes and backups)?", "options": ["Amazon S3", "Amazon EC2", "Amazon RDS", "AWS Lambda"], "correctIndex": 0},
        {"question": "What is the main advantage of autoscaling groups in cloud deployments?", "options": ["Automatically adjusts compute capacity based on traffic load", "Eliminates databases", "Replaces HTTPS", "Compiles frontend CSS"], "correctIndex": 0},
        {"question": "What does IAM stand for in AWS/GCP/Azure?", "options": ["Identity and Access Management", "Internet Application Monitor", "Internal API Mesh", "Instance Auto Migration"], "correctIndex": 0},
        {"question": "Which HTTP status code is typically returned by a healthy load-balancer readiness probe?", "options": ["200 OK", "404 Not Found", "503 Service Unavailable", "301 Redirect"], "correctIndex": 0},
        {"question": "What is Infrastructure as Code (IaC) exemplified by Terraform?", "options": ["Managing cloud resources via version-controlled declarative files", "Writing HTML forms", "Manual SSH clicking", "Browser caching"], "correctIndex": 0},
    ],
    "ml": [
        {"question": "What is overfitting in Machine Learning?", "options": ["Model memorizes training noise and generalizes poorly to unseen test data", "Model trains too fast", "Dataset has too many labels", "Loss reaches zero on test set"], "correctIndex": 0},
        {"question": "Which metric is best for evaluating an imbalanced binary classification dataset?", "options": ["F1-Score / Precision-Recall AUC", "Raw Accuracy only", "Mean Squared Error", "R-squared"], "correctIndex": 0},
        {"question": "Why do we split data into train, validation, and test sets?", "options": ["To tune hyperparameters without leaking final test evaluation", "To duplicate rows", "To speed up CSV parsing", "To remove features"], "correctIndex": 0},
        {"question": "Which technique prevents overfitting in neural networks by randomly zeroing activations?", "options": ["Dropout", "Gradient explosion", "One-hot encoding", "Upsampling"], "correctIndex": 0},
        {"question": "Which algorithm is used for supervised regression problems?", "options": ["Linear / Random Forest Regression", "K-Means Clustering", "PCA", "Apriori"], "correctIndex": 0},
    ],
    "api": [
        {"question": "Which HTTP method is idempotent and replaces an existing resource?", "options": ["PUT", "POST", "CONNECT", "TRACE"], "correctIndex": 0},
        {"question": "What HTTP status code should an API return for unauthorized (missing/invalid token) access?", "options": ["401 Unauthorized", "200 OK", "404 Not Found", "500 Internal Server Error"], "correctIndex": 0},
        {"question": "What does JWT stand for in stateless API authentication?", "options": ["JSON Web Token", "Java Web Transfer", "Joint Worker Thread", "JSON Wire Transport"], "correctIndex": 0},
        {"question": "Why is rate limiting applied to login and public API endpoints?", "options": ["To prevent brute-force attacks and resource exhaustion", "To slow down database indexes", "To compress JSON", "To replace TLS"], "correctIndex": 0},
        {"question": "Which OpenAPI/Swagger benefit helps frontend and backend teams?", "options": ["Interactive schema-validated API documentation", "Automatic SQL migrations", "Zero-latency DNS", "Browser storage"], "correctIndex": 0},
    ],
}


def get_emergency_quiz(skill: str) -> list[dict]:
    key = skill.lower().strip() if skill else ""

    bank_key = None
    if "java" in key and "script" not in key:
        bank_key = "java"
    elif "python" in key or "django" in key or "flask" in key or "fastapi" in key:
        bank_key = "python"
    elif "typescript" in key or key == "ts":
        bank_key = "typescript"
    elif "javascript" in key or key == "js":
        bank_key = "javascript"
    elif "html" in key:
        bank_key = "html"
    elif "css" in key or "tailwind" in key or "sass" in key or "bootstrap" in key:
        bank_key = "css"
    elif "react" in key or "next" in key:
        bank_key = "react"
    elif "node" in key or "express" in key:
        bank_key = "node"
    elif "sql" in key or "postgres" in key or "mysql" in key or "sqlite" in key or "oracle" in key:
        bank_key = "sql"
    elif "docker" in key or "kubernetes" in key:
        bank_key = "docker"
    elif "git" in key:
        bank_key = "git"
    elif "linux" in key or "ubuntu" in key or "bash" in key or "shell" in key:
        bank_key = "linux"
    elif "c++" in key or "cpp" in key or key == "c":
        bank_key = "cpp"
    elif "data structure" in key or "algorithm" in key or "dsa" in key:
        bank_key = "dsa"
    elif "aws" in key or "azure" in key or "gcp" in key or "cloud" in key or "terraform" in key or "ci/cd" in key:
        bank_key = "cloud"
    elif "machine learning" in key or "deep learning" in key or "tensorflow" in key or "pytorch" in key or "scikit" in key or "nlp" in key:
        bank_key = "ml"
    elif "rest" in key or "api" in key or "graphql" in key or "microservice" in key:
        bank_key = "api"

    if bank_key and bank_key in OFFLINE_QUESTION_BANKS:
        pool = OFFLINE_QUESTION_BANKS[bank_key]
        selected = random.sample(pool, k=min(5, len(pool)))
        return [_shuffle_question(q) for q in selected]

    return [
        {"question": f"In software engineering, what is a primary production use case of {skill}?", "options": ["Reliable application/system delivery", "Replacing hardware CPUs", "Bypassing network protocols", "Eliminating version control"], "correctIndex": 0},
        {"question": f"Which practice improves team maintainability when working with {skill}?", "options": ["Automated tests, code reviews, and version control", "Hardcoding credentials in source", "Skipping error handling", "Editing production directly without staging"], "correctIndex": 0},
        {"question": f"Before deploying a {skill}-based service, what should be verified?", "options": ["Environment variables, input validation, and dependency pinning", "Disabling authentication", "Exposing debug tracebacks publicly", "Removing database indexes"], "correctIndex": 0},
        {"question": f"What helps diagnose performance regressions in a {skill} workload?", "options": ["Structured logging, profiling, and query/latency metrics", "Deleting logs on startup", "Increasing retry loops infinitely", "Ignoring timeouts"], "correctIndex": 0},
        {"question": f"How should sensitive secrets used alongside {skill} be managed?", "options": ["Injected via environment variables / secret managers, never committed to Git", "Stored in plaintext HTML comments", "Shared in public URL query strings", "Hardcoded in client JS"], "correctIndex": 0},
    ]
