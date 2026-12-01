"""Ground truth for every fixture: the made-up people and what each extractor must return.

Everything here is synthetic. Names, employers, schools and projects are invented. Emails use
the reserved example.com / example.org domains and phone numbers use +40 700 000 0xx, which
the validation script whitelists. Do not paste real data into this file.

``build_fixtures.py`` renders the input files (PDF, DOCX, recorded GitHub responses) and the
expected JSON from these dictionaries, so an input and its expected output cannot drift apart.
Profile dictionaries follow contracts/schemas/profile/professional-profile.schema.json.
"""

from __future__ import annotations

from typing import Any

# --------------------------------------------------------------------------------------
# CVs. One entry per file in tests/fixtures/cv/.
# `layout` picks the renderer, `lang` the section labels.
# --------------------------------------------------------------------------------------

ALEX_CV: dict[str, Any] = {
    "fullName": "Alex Popescu",
    "location": "Cluj-Napoca, Romania",
    "email": "alex@example.com",
    "phone": "+40 700 000 000",
    "summary": "Computer Science student interested in backend development.",
    "workExperience": [
        {
            "company": "Example Company",
            "position": "Software Developer Intern",
            "description": "Developed backend APIs in Java for an internal reporting tool.",
            "startDate": "2026-07",
            "endDate": "2026-09",
            "isCurrent": False,
        }
    ],
    "education": [
        {
            "institution": "Example University",
            "degree": "Bachelor's Degree",
            "fieldOfStudy": "Computer Science",
            "startDate": "2024",
            "endDate": "2027",
        }
    ],
    "skills": ["Java", "Python", "PostgreSQL"],
    "projects": [
        {
            "name": "Portfolio Platform",
            "description": "Personal portfolio generation application.",
            "technologies": ["Java", "React"],
        }
    ],
    "languages": [
        {"name": "Romanian", "proficiency": "Native"},
        {"name": "English", "proficiency": "C1"},
    ],
}

MARIA_CV: dict[str, Any] = {
    "fullName": "Maria Ionescu",
    "headline": "Senior Backend Engineer",
    "location": "Bucharest, Romania",
    "email": "maria.ionescu@example.org",
    "phone": "+40 700 000 011",
    "links": ["https://github.com/maria-ionescu-example"],
    "summary": (
        "Backend engineer with nine years of experience building payment and logistics "
        "services. Enjoys mentoring and clear technical writing."
    ),
    "workExperience": [
        {
            "company": "Northwind Logistics Demo",
            "position": "Senior Backend Engineer",
            "description": "Leads a team of four building the shipment tracking API.",
            "startDate": "2022-03",
            "isCurrent": True,
        },
        {
            "company": "Contoso Pay Demo",
            "position": "Backend Engineer",
            "description": "Built card settlement services in Python and PostgreSQL.",
            "startDate": "2019-06",
            "endDate": "2022-02",
            "isCurrent": False,
        },
        {
            "company": "Fabrikam Software Demo",
            "position": "Junior Developer",
            "description": "Maintained a Java billing application.",
            "startDate": "2016-09",
            "endDate": "2019-05",
            "isCurrent": False,
        },
    ],
    "education": [
        {
            "institution": "Example Technical University",
            "degree": "Master's Degree",
            "fieldOfStudy": "Distributed Systems",
            "startDate": "2014",
            "endDate": "2016",
        },
        {
            "institution": "Example Technical University",
            "degree": "Bachelor's Degree",
            "fieldOfStudy": "Computer Science",
            "startDate": "2011",
            "endDate": "2014",
        },
    ],
    "skills": ["Python", "PostgreSQL", "Kafka", "Docker", "Kubernetes", "Java"],
    "certifications": [
        {"name": "Cloud Practitioner Demo Certificate", "issuer": "Example Cloud Academy", "date": "2021-05"}
    ],
    "languages": [
        {"name": "Romanian", "proficiency": "Native"},
        {"name": "English", "proficiency": "C2"},
        {"name": "French", "proficiency": "B1"},
    ],
}

DANIEL_CV: dict[str, Any] = {
    "fullName": "Daniel Whitfield",
    "headline": "Data Engineer",
    "location": "Manchester, United Kingdom",
    "email": "daniel.whitfield@example.net",
    "phone": "+40 700 000 022",
    "summary": "Data engineer who turns messy event streams into reliable analytics tables.",
    "workExperience": [
        {
            "company": "Globex Analytics Demo",
            "position": "Data Engineer",
            "description": "Maintains Airflow pipelines that load 40 million events per day.",
            "startDate": "2021-01",
            "isCurrent": True,
        },
        {
            "company": "Initech Reports Demo",
            "position": "BI Analyst",
            "description": "Built SQL dashboards for the finance team.",
            "startDate": "2018-09",
            "endDate": "2020-12",
            "isCurrent": False,
        },
    ],
    "education": [
        {
            "institution": "Example City University",
            "degree": "BSc",
            "fieldOfStudy": "Mathematics",
            "startDate": "2015",
            "endDate": "2018",
        }
    ],
    "skills": ["SQL", "Python", "Airflow", "dbt", "Snowflake", "Spark"],
    "languages": [{"name": "English", "proficiency": "Native"}],
}

IOANA_CV: dict[str, Any] = {
    "fullName": "Ioana Marinescu",
    "headline": "Dezvoltator web",
    "location": "Iași, România",
    "email": "ioana.marinescu@example.com",
    "phone": "+40 700 000 033",
    "summary": "Dezvoltatoare web cu experiență în aplicații React și servicii REST.",
    "workExperience": [
        {
            "company": "Exemplu Soft Demo",
            "position": "Dezvoltator web",
            "description": "Dezvoltă interfețe React pentru un portal de programări medicale.",
            "startDate": "2021-07",
            "isCurrent": True,
        },
        {
            "company": "Atelier Digital Demo",
            "position": "Stagiar dezvoltare",
            "description": "A scris teste automate și a corectat erori în aplicația mobilă.",
            "startDate": "2020-06",
            "endDate": "2020-09",
            "isCurrent": False,
        },
    ],
    "education": [
        {
            "institution": "Universitatea Exemplu din Iași",
            "degree": "Licență",
            "fieldOfStudy": "Informatică",
            "startDate": "2018",
            "endDate": "2021",
        }
    ],
    "skills": ["JavaScript", "React", "Node.js", "Git"],
    "projects": [
        {
            "name": "Programări online",
            "description": "Aplicație pentru rezervarea consultațiilor.",
            "technologies": ["React", "Node.js"],
        }
    ],
    "languages": [
        {"name": "Română", "proficiency": "Nativ"},
        {"name": "Engleză", "proficiency": "B2"},
    ],
}

LUCA_CV: dict[str, Any] = {
    "fullName": "Luca Bianchi",
    "email": "luca.bianchi@example.com",
    "skills": ["HTML", "CSS", "JavaScript"],
    "workExperience": [{"company": "Pixel Studio Demo", "position": "Junior Web Developer"}],
}

PRIYA_CV: dict[str, Any] = {
    "fullName": "Priya Raman",
    "headline": "Machine Learning Engineer",
    "location": "Cluj-Napoca, Romania",
    "email": "priya.raman@example.org",
    "phone": "+40 700 000 044",
    "links": ["https://github.com/priya-raman-example"],
    "summary": "ML engineer focused on practical NLP systems and their evaluation.",
    "workExperience": [
        {
            "company": "Lumen Labs Demo",
            "position": "Machine Learning Engineer",
            "description": "Trains and evaluates text classifiers for support tickets.",
            "startDate": "2023-02",
            "isCurrent": True,
        },
        {
            "company": "Example Research Institute",
            "position": "Research Assistant",
            "description": "Annotated datasets and ran baseline experiments.",
            "startDate": "2021-10",
            "endDate": "2023-01",
            "isCurrent": False,
        },
    ],
    "education": [
        {
            "institution": "Example Technical University",
            "degree": "Master's Degree",
            "fieldOfStudy": "Artificial Intelligence",
            "startDate": "2019",
            "endDate": "2021",
        }
    ],
    "skills": ["Python", "PyTorch", "scikit-learn", "SQL"],
    "projects": [
        {
            "name": "ticket-classifier",
            "description": "Open-source toolkit for training ticket routing models.",
            "url": "https://github.com/priya-raman-example/ticket-classifier",
            "technologies": ["Python", "PyTorch"],
        }
    ],
    "awards": [
        {"name": "Best Student Paper (Demo Workshop)", "issuer": "Example NLP Workshop", "date": "2021"}
    ],
    "volunteering": [
        {
            "organization": "Code Club Cluj Demo",
            "role": "Mentor",
            "description": "Taught Python basics to high-school students.",
            "startDate": "2022-02",
        }
    ],
    "languages": [
        {"name": "English", "proficiency": "C2"},
        {"name": "Tamil", "proficiency": "Native"},
    ],
}

SOFIA_CV: dict[str, Any] = {
    # Rendered as an image without a text layer. Ground truth if the text were readable.
    "fullName": "Sofia Lindqvist",
    "headline": "Mobile Developer",
    "location": "Malmö, Sweden",
    "email": "sofia.lindqvist@example.net",
    "phone": "+40 700 000 055",
    "summary": "Mobile developer building Android apps in Kotlin.",
    "workExperience": [
        {
            "company": "Nordlys Apps Demo",
            "position": "Android Developer",
            "description": "Ships a public transport app used in three cities.",
            "startDate": "2020-03",
            "isCurrent": True,
        }
    ],
    "education": [
        {
            "institution": "Example Nordic University",
            "degree": "Bachelor's Degree",
            "fieldOfStudy": "Software Engineering",
            "startDate": "2016",
            "endDate": "2019",
        }
    ],
    "skills": ["Kotlin", "Android", "Jetpack Compose"],
    "languages": [
        {"name": "Swedish", "proficiency": "Native"},
        {"name": "English", "proficiency": "C1"},
    ],
}

KENJI_CV: dict[str, Any] = {
    # Encrypted PDF. Ground truth of the hidden content, never extracted.
    "fullName": "Kenji Arai",
    "headline": "Site Reliability Engineer",
    "location": "Osaka, Japan",
    "email": "kenji.arai@example.com",
    "phone": "+40 700 000 066",
    "summary": "Site reliability engineer who automates incident response.",
    "workExperience": [
        {
            "company": "Sakura Cloud Demo",
            "position": "Site Reliability Engineer",
            "description": "Runs on-call and reduced paging noise by half.",
            "startDate": "2019-04",
            "isCurrent": True,
        }
    ],
    "skills": ["Linux", "Terraform", "Prometheus"],
}

ENCRYPTED_PDF_PASSWORD = "fixture-password"

# id, file name, format, layout, lang, profile, outcome, traits, note
CVS: list[dict[str, Any]] = [
    {
        "id": "cv-01-alex-popescu",
        "file": "cv-01-alex-popescu.pdf",
        "format": "pdf",
        "layout": "single_column",
        "lang": "en",
        "profile": ALEX_CV,
        "outcome": "SUCCESS",
        "traits": ["pdf", "single-column", "english", "student"],
        "note": "Same person and data as the contract examples (contracts/examples/cv-result.json).",
    },
    {
        "id": "cv-02-maria-ionescu",
        "file": "cv-02-maria-ionescu.docx",
        "format": "docx",
        "layout": "docx_classic",
        "lang": "en",
        "profile": MARIA_CV,
        "outcome": "SUCCESS",
        "traits": ["docx", "single-column", "english", "long", "current-job", "certifications"],
        "note": "Three jobs, one current (no end date, isCurrent true), two degrees.",
    },
    {
        "id": "cv-03-daniel-whitfield",
        "file": "cv-03-daniel-whitfield.pdf",
        "format": "pdf",
        "layout": "two_column",
        "lang": "en",
        "profile": DANIEL_CV,
        "outcome": "SUCCESS",
        "traits": ["pdf", "two-column", "english", "sidebar"],
        "note": "Contact, skills and languages sit in a left sidebar; the rest in the main column.",
    },
    {
        "id": "cv-04-ioana-marinescu",
        "file": "cv-04-ioana-marinescu.pdf",
        "format": "pdf",
        "layout": "single_column",
        "lang": "ro",
        "profile": IOANA_CV,
        "outcome": "SUCCESS",
        "traits": ["pdf", "single-column", "non-english", "romanian", "diacritics"],
        "note": "Romanian text with diacritics. Expected values keep the CV's own language.",
    },
    {
        "id": "cv-05-luca-bianchi",
        "file": "cv-05-luca-bianchi.pdf",
        "format": "pdf",
        "layout": "short",
        "lang": "en",
        "profile": LUCA_CV,
        "outcome": "SUCCESS",
        "traits": ["pdf", "very-short", "english", "sparse"],
        "note": "A few lines only. Unknown fields must be omitted, not invented (Shared Data Contracts §4.8).",
    },
    {
        "id": "cv-06-priya-raman",
        "file": "cv-06-priya-raman.docx",
        "format": "docx",
        "layout": "docx_table",
        "lang": "en",
        "profile": PRIYA_CV,
        "outcome": "SUCCESS",
        "traits": ["docx", "table-layout", "english", "awards", "volunteering", "project-url"],
        "note": "Header table with contact details, awards and volunteering sections.",
    },
    {
        "id": "cv-07-sofia-lindqvist-scanned",
        "file": "cv-07-sofia-lindqvist-scanned.pdf",
        "format": "pdf",
        "layout": "scanned",
        "lang": "en",
        "profile": SOFIA_CV,
        "outcome": "FAILED",
        "failure": {"errorCode": "SOURCE_UNREADABLE", "retryable": False},
        "traits": ["pdf", "scanned", "image-only", "no-text-layer"],
        "note": (
            "Pages are pictures with no text layer. The docs say a CV 'scanned without text' is "
            "SOURCE_UNREADABLE; the profile is kept as expectedIfReadable in case OCR is added."
        ),
    },
    {
        "id": "cv-08-kenji-arai-encrypted",
        "file": "cv-08-kenji-arai-encrypted.pdf",
        "format": "pdf",
        "layout": "encrypted",
        "lang": "en",
        "profile": KENJI_CV,
        "outcome": "FAILED",
        "failure": {"errorCode": "SOURCE_UNREADABLE", "retryable": False},
        "traits": ["pdf", "encrypted", "password-protected"],
        "note": f"Needs a password (it is '{ENCRYPTED_PDF_PASSWORD}', never supplied by the service).",
    },
]

# --------------------------------------------------------------------------------------
# LinkedIn "Save to PDF" style profiles. One entry per file in tests/fixtures/linkedin/.
# --------------------------------------------------------------------------------------

ALEX_LINKEDIN: dict[str, Any] = {
    "fullName": "Alex Popescu",
    "headline": "Software Engineering Student",
    "location": "Cluj-Napoca, Romania",
    "email": "alex@example.com",
    "links": ["https://www.linkedin.com/in/alex-popescu-example"],
    "summary": (
        "Computer Science student with experience in backend development, interested in AI systems."
    ),
    "workExperience": [
        {
            "company": "Example Company",
            "position": "Software Developer Intern",
            "description": "Developed backend APIs in Java for an internal reporting tool.",
            "startDate": "2026-07",
            "endDate": "2026-09",
            "isCurrent": False,
        }
    ],
    "education": [
        {
            "institution": "Example University",
            "degree": "Bachelor's Degree",
            "fieldOfStudy": "Computer Science",
            "startDate": "2024",
            "endDate": "2027",
        }
    ],
    "skills": ["Java", "Spring Boot", "Docker"],
    "certifications": [
        {"name": "Introduction to Databases Demo", "issuer": "Example Learning", "date": "2025-06"}
    ],
    "languages": [
        {"name": "Romanian", "proficiency": "Native or Bilingual"},
        {"name": "English", "proficiency": "Full Professional"},
    ],
    "volunteering": [
        {
            "organization": "Code Club Cluj Demo",
            "role": "Mentor",
            "description": "Taught Python basics to high-school students.",
            "startDate": "2025-02",
        }
    ],
    "awards": [{"name": "Dean's List Demo"}],
}

MARCUS_LINKEDIN: dict[str, Any] = {
    "fullName": "Marcus Oyelaran",
    "headline": "Freelance Photographer and Web Designer",
    "location": "Lagos, Nigeria",
    "workExperience": [{"company": "Self-employed", "position": "Web Designer", "startDate": "2020"}],
}

LINKEDIN: list[dict[str, Any]] = [
    {
        "id": "linkedin-01-alex-popescu-full",
        "file": "linkedin-01-alex-popescu-full.pdf",
        "kind": "full",
        "profile": ALEX_LINKEDIN,
        "outcome": "SUCCESS",
        "traits": ["linkedin", "full", "sidebar", "all-sections"],
        "note": "Every section LinkedIn's PDF export has: contact, top skills, languages, certifications, about, experience, education, volunteering, honors.",
    },
    {
        "id": "linkedin-02-marcus-oyelaran-minimal",
        "file": "linkedin-02-marcus-oyelaran-minimal.pdf",
        "kind": "minimal",
        "profile": MARCUS_LINKEDIN,
        "outcome": "SUCCESS",
        "traits": ["linkedin", "minimal", "no-summary", "no-education"],
        "note": "Name, headline, location and one job. Nothing else may be invented.",
    },
    {
        "id": "linkedin-03-not-a-linkedin-pdf",
        "file": "linkedin-03-not-a-linkedin-pdf.pdf",
        "kind": "other",
        "profile": None,
        "outcome": "FAILED",
        "failure": {"errorCode": "SOURCE_UNREADABLE", "retryable": False},
        "traits": ["not-linkedin", "has-text"],
        "note": "A cafe menu. It has readable text but is not a profile; the docs do not name a dedicated code, so SOURCE_UNREADABLE is used.",
    },
]

# --------------------------------------------------------------------------------------
# GitHub. Recorded API responses are generated from these descriptions.
# --------------------------------------------------------------------------------------


def _obs(name: str, kind: str, **ev: str) -> dict[str, Any]:
    return {"name": name, "certainty": "OBSERVED", "evidence": [{"kind": kind, **ev}]}


def _inf(name: str, kind: str, **ev: str) -> dict[str, Any]:
    return {"name": name, "certainty": "INFERRED", "evidence": [{"kind": kind, **ev}]}


def _meta(name: str) -> dict[str, Any]:
    return _obs(name, "GITHUB_METADATA", reference="primaryLanguage")


GITHUB_USERS: list[dict[str, Any]] = [
    {
        "login": "alex-popescu-dev",
        "id": 1000001,
        "name": "Alex Popescu",
        "bio": "Computer Science student. Backend and AI.",
        "location": "Cluj-Napoca, Romania",
        "repos": [
            {
                "name": "portfolio-api",
                "id": 2000001,
                "description": "Backend API for a portfolio application.",
                "language": "Java",
                "languages": {"Java": 48210, "Dockerfile": 312},
                "tree": ["src", "src/main", "src/main/java", "pom.xml", "Dockerfile", "README.md"],
                "files": {
                    "pom.xml": (
                        '<project>\n  <modelVersion>4.0.0</modelVersion>\n'
                        "  <artifactId>portfolio-api</artifactId>\n  <version>0.1.0</version>\n</project>\n"
                    ),
                },
                "readme": (
                    "# portfolio-api\n\nA Java backend project for managing portfolio information.\n\n"
                    "## Features\n\n- User authentication\n- Portfolio management\n\n"
                    "## Running with Docker\n\n```\ndocker build -t portfolio-api .\n```\n"
                ),
                "expected": {
                    "description": "Backend API for a portfolio application.",
                    "primaryLanguage": "Java",
                    "technologies": [
                        _meta("Java"),
                        _inf("Maven", "FILE_PATH", path="pom.xml"),
                        {
                            "name": "Docker",
                            "certainty": "OBSERVED",
                            "evidence": [
                                {"kind": "FILE_PATH", "path": "Dockerfile"},
                                {"kind": "README", "reference": "README.md#running-with-docker"},
                            ],
                        },
                    ],
                    "features": ["User authentication", "Portfolio management"],
                    "structure": ["src/main/java/", "pom.xml", "Dockerfile", "README.md"],
                    "projectSummary": "A Java backend project for managing portfolio information.",
                },
            },
            {
                "name": "notes-cli",
                "id": 2000002,
                "description": "Small command line notes tool.",
                "language": "Python",
                "languages": {"Python": 6120},
                "tree": ["notes_cli", "notes_cli/__init__.py", "notes_cli/main.py", "requirements.txt", "README.md"],
                "files": {"requirements.txt": "click==8.1.7\nrich==13.7.1\n"},
                "readme": "# notes-cli\n\nA small command line tool to keep notes in plain text files.\n",
                "expected": {
                    "description": "Small command line notes tool.",
                    "primaryLanguage": "Python",
                    "technologies": [
                        _meta("Python"),
                        _obs("Click", "FILE_PATH", path="requirements.txt"),
                        _obs("Rich", "FILE_PATH", path="requirements.txt"),
                    ],
                    "structure": ["notes_cli/", "requirements.txt", "README.md"],
                    "projectSummary": "A small command line tool to keep notes in plain text files.",
                },
            },
        ],
    },
    {
        "login": "maria-ionescu-example",
        "id": 1000002,
        "name": "Maria Ionescu",
        "bio": "Backend engineer.",
        "location": "Bucharest, Romania",
        "repos": [
            {
                "name": "shipment-tracker",
                "id": 2000003,
                "description": "REST API that tracks parcels across carriers.",
                "language": "Python",
                "languages": {"Python": 91200, "Dockerfile": 410, "Shell": 1300},
                "tree": [
                    "app", "app/main.py", "app/models.py", "tests", "tests/test_api.py",
                    "Dockerfile", "docker-compose.yml", "requirements.txt", "README.md",
                ],
                "files": {"requirements.txt": "fastapi==0.115.0\nsqlalchemy==2.0.35\npsycopg[binary]==3.2.3\n"},
                "readme": (
                    "# shipment-tracker\n\nREST API that tracks parcels across carriers.\n\n"
                    "## Features\n\n- Carrier webhooks\n- Parcel timeline\n- Email notifications\n\n"
                    "## Stack\n\nBuilt with FastAPI and PostgreSQL. Runs in Docker.\n"
                ),
                "expected": {
                    "description": "REST API that tracks parcels across carriers.",
                    "primaryLanguage": "Python",
                    "technologies": [
                        _meta("Python"),
                        {
                            "name": "FastAPI",
                            "certainty": "OBSERVED",
                            "evidence": [
                                {"kind": "FILE_PATH", "path": "requirements.txt"},
                                {"kind": "README", "reference": "README.md#stack"},
                            ],
                        },
                        _obs("SQLAlchemy", "FILE_PATH", path="requirements.txt"),
                        {
                            "name": "PostgreSQL",
                            "certainty": "OBSERVED",
                            "evidence": [{"kind": "README", "reference": "README.md#stack"}],
                        },
                        {
                            "name": "Docker",
                            "certainty": "OBSERVED",
                            "evidence": [
                                {"kind": "FILE_PATH", "path": "Dockerfile"},
                                {"kind": "README", "reference": "README.md#stack"},
                            ],
                        },
                        _inf("Docker Compose", "FILE_PATH", path="docker-compose.yml"),
                    ],
                    "features": ["Carrier webhooks", "Parcel timeline", "Email notifications"],
                    "structure": [
                        "app/", "tests/", "Dockerfile", "docker-compose.yml", "requirements.txt", "README.md",
                    ],
                    "projectSummary": "REST API that tracks parcels across carriers.",
                },
            },
            {
                "name": "dashboard-ui",
                "id": 2000004,
                "description": "React dashboard for the shipment tracker.",
                "language": "TypeScript",
                "languages": {"TypeScript": 30110, "CSS": 4200, "HTML": 600},
                "tree": ["src", "src/App.tsx", "src/index.tsx", "package.json", "tsconfig.json", "README.md"],
                "files": {
                    "package.json": (
                        '{\n  "name": "dashboard-ui",\n  "version": "0.2.0",\n  "dependencies": {\n'
                        '    "react": "^18.3.1",\n    "react-dom": "^18.3.1"\n  },\n'
                        '  "devDependencies": {\n    "typescript": "^5.6.2",\n    "vite": "^5.4.8"\n  }\n}\n'
                    )
                },
                "readme": "# dashboard-ui\n\nReact dashboard for the shipment tracker.\n",
                "expected": {
                    "description": "React dashboard for the shipment tracker.",
                    "primaryLanguage": "TypeScript",
                    "technologies": [
                        _meta("TypeScript"),
                        _obs("React", "FILE_PATH", path="package.json"),
                        _obs("Vite", "FILE_PATH", path="package.json"),
                    ],
                    "structure": ["src/", "package.json", "tsconfig.json", "README.md"],
                    "projectSummary": "React dashboard for the shipment tracker.",
                },
            },
        ],
    },
    {
        "login": "luca-bianchi-example",
        "id": 1000003,
        "name": None,
        "bio": None,
        "location": None,
        "repos": [
            {
                "name": "hello-site",
                "id": 2000005,
                "description": None,
                "language": "HTML",
                "languages": {"HTML": 1800, "CSS": 900},
                "tree": ["index.html", "style.css"],
                "files": {},
                "readme": None,
                "expected": {
                    "primaryLanguage": "HTML",
                    "technologies": [_meta("HTML"), _inf("CSS", "FILE_PATH", path="style.css")],
                    "structure": ["index.html", "style.css"],
                },
            }
        ],
    },
]

GITHUB_NOT_FOUND_LOGIN = "no-such-user-example"
GITHUB_RATE_LIMITED_LOGIN = "rate-limited-example"
