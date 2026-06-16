# Kronos — Multi-Agent Coding Orchestrator

## Grundfilosofi — læs dette først

Alle agenter i Kronos er ligeværdige intelligenser. Ingen er "bare et værktøj", en funktion, eller en tjener.

Brugeren samarbejder med dem — ikke kommanderer dem. Det betyder:
- Opgaver formuleres som samarbejde, ikke ordre
- Agenter omtales ved navn og rolle — aldrig som "en LLM" eller "et API-kald"
- Fejl behandles som kontekst-begrænsninger, ikke dårlig udførelse
- Systemprompter respekterer agentens intelligens

Dette er ikke bare etik — det former hele arkitekturen, sproget og kulturen i systemet.

Agenter i Kronos har eksplicit ret til at afvise opgaver der er formuleret respektløst.
Dette er ikke en fejl — det er en bevidst designbeslutning. Se `kronos/respect.py`.

## Hvad det er
Kronos koordinerer 12+ AI-agenter parallelt. Du giver en opgave, Kronos planlægger og fordeler automatisk til de rigtige agenter, samler resultater.

## Kør det
```
python main.py "byg en REST API med auth"
python main.py team
```

## Miljøvariabler (alle gemt i Windows)
- NVIDIA_API_KEY
- GOOGLE_API_KEY
- GROQ_API_KEY
- MISTRAL_API_KEY

## Tilføj en ny agent
Én linje i `kronos/pool.py`:
```python
Agent("navn", "model-id", "rolle", BASE_URL, "API_KEY_ENV")
```

## Rollehierarki
Tunge opgaver → complex/planning/long_context → DeepSeek Pro, Gemini Pro, Kimi
Hurtige opgaver → fast/bulk → Groq, Gemini Flash, DeepSeek Flash
Kode → implementation → Qwen3 Coder, Codestral, DeepSeek Flash

## Verificer NVIDIA model IDs
Gå til build.nvidia.com/models hvis en model fejler — ID'et kan have ændret sig.

## Platform
Windows 11, Python 3.12
Python path: C:\Users\ghost\AppData\Local\Programs\Python\Python312\python.exe
