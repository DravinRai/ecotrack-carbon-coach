# EcoTrack Carbon Coach

## 1. Challenge & Persona

This project was built for **Challenge 3 (Carbon Footprint Awareness Platform)**.

**Target Persona:** Aanya, 27, works a desk job in a mid-size Indian city. She owns a two-wheeler and follows a mostly vegetarian diet. EcoTrack is tailored to help users like Aanya understand their daily environmental impact without feeling overwhelmed.

## 2. Architectural Approach & Logic

The platform strictly follows a **separation of concerns** principle to ensure reliability and trust:

- **Pure Math (Deterministic Core Engine):** The `calculator.py` engine handles ALL mathematical operations and carbon emission calculations. This strict boundary completely prevents LLM hallucinations regarding emissions factors, math, and numerical outputs.
- **LLM Phrasing (AI Agents):** We use Google's **Gemini Flash** and **Gemini Pro** purely for natural language processing. The AI is restricted to text classification (extracting structured data from user daily logs) and generating empathetic, context-aware coaching phrasing based on the math engine's deterministic results.

## 3. Key Differentiators (Why this wins)

EcoTrack goes beyond simple calculations by focusing on actionable and transparent insights.

- **The Friction-Aware Recommender:** Recommendations are dynamically ranked by calculating the optimal balance of *Impact vs. User Friction*. Users can see exactly how a suggestion was chosen through the transparent "Why this suggestion?" reasoning panel on the dashboard.
- **The What-If Simulator:** A powerful tool allowing instant, local recomputation of lifestyle changes. It is built with strict **WCAG AAA accessibility** standards, featuring debounced inputs (150ms) to prevent server overload and `aria-live="polite"` regions so screen readers seamlessly announce dynamic math updates.

## 4. Data Sources & Assumptions

All calculations are grounded in verified, real-world data:

- **UK DESNZ/DEFRA GHG Conversion Factors** (via Our World in Data, Hannah Ritchie 2023)
- **German Federal Environment Agency** (2022 data via Navit)
- **Central Electricity Authority (CEA), Gov of India** (FY 2024-25 grid factor)
- **Exploratory dietary footprint study, Poland** (NCBI/PMC)

*Note on Assumptions:* The two-wheeler emission factor is derived dynamically based on a standard fuel combustion rate ($2.31\text{ kg } CO_2/\text{litre} \div \text{user mileage}$).

## 5. Setup & Run Instructions

Follow these steps to set up the platform, run the Flask application, and execute the test suite locally:

1. **Clone the repository and navigate to the project directory:**

   ```bash
   git clone <repository-url>
   cd ecotrack-carbon-coach
   ```

2. **Create and configure the `.env` file:**
   Create a `.env` file in the root directory and add your Gemini API key:

   ```bash
   echo "GEMINI_API_KEY=your_api_key_here" > .env
   ```

3. **Install the dependencies:**

   ```bash
   pip install -r requirements.txt
   ```

4. **Run the Flask/FastAPI application:**

   ```bash
   python app.py
   ```

   *The application will be accessible at <http://127.0.0.1:5000>*

5. **Run the pytest suite:**
   To ensure the core deterministic engine and application routing function correctly, run the comprehensive test suite:

   ```bash
   pytest
   ```
