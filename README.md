# Exam Suite Pro

[![Python Version](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

An open-source, lightweight exam simulator and PDF parser built with Python and Tkinter. This application allows you to extract questions directly from formatted text PDFs, edit them, and run simulated practice tests with real-time scoring.

---

## 🚀 Features

- **PDF Importing:** Automatically parse multiple-choice and fill-in-the-blank questions from document files.
- **Exam Testing Engine:** Secure exam modes with countdown timers or dynamic practice sessions.
- **Visual Analytics:** Generates score reports featuring interactive progress charts.
- **Session Recovery:** Auto-saves progress to protect your data if the window closes unexpectedly.

---

## 🛠️ Installation & Setup

### Prerequisites
Make sure you have Python 3.8 or higher installed on your system.

### Step-by-Step Guide

1. **Clone the repository:**
   ```bash
   git clone [https://github.com/JerosNL/exam-suite-pro.git](https://github.com/JerosNL/exam-suite-pro.git)
   cd exam-suite-pro
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Run the application:**
   ```bash
   python main.py
   ```

---

## 📖 How to Use

- **Importing an Exam:** Click on **Import from PDF**, select your exam PDF, and follow the prompts to name and save your new `.exam` file.
- **Loading an Exam:** Use the **Load Exam File** button to open any previously saved `.exam` or `.json` file.
- **Practice Mode:** Turn on Practice Mode to see real-time answer evaluations and explanations as you go.
- **Secure Exam Mode:** Set a strict countdown timer to simulate real testing environments.

---

## 🤝 Contributing

Contributions are what make the open-source community such an amazing place to learn, inspire, and create. Any contributions you make are **greatly appreciated**.

1. Fork the Project
2. Create your Feature Branch (`git checkout -b feature/AmazingFeature`)
3. Commit your Changes (`git commit -m 'Add some AmazingFeature'`)
4. Push to the Branch (`git push origin feature/AmazingFeature`)
5. Open a Pull Request

---

## 📄 License

Distributed under the MIT License. See `LICENSE` for more information.