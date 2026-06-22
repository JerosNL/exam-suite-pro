import fitz
import json
import re
import tkinter as tk
import os

AUTOSAVE_FILE = "autosave.exam"
from tkinter import filedialog, messagebox, simpledialog, ttk
from dataclasses import dataclass, asdict, field
from typing import List, Optional
from datetime import datetime


# ===================================
# Domain Model
# ===================================

@dataclass
class Question:
    number: int
    text: str
    qtype: str
    options: List[str] = field(default_factory=list)
    correct_answer: List[str] = field(default_factory=list)
    user_answer: Optional[str] = None
    marked_for_review: bool = False
    max_selections: int = 1


    def is_correct(self) -> bool:
        if self.user_answer is None:
            return False

        if self.qtype == "mcq":
            if not self.correct_answer:
                return False

            # Normalize answers
            user_answers = sorted([a.strip().upper() for a in self.user_answer.split(",")])
            answers_to_check = getattr(self, "remapped_correct", self.correct_answer)
            correct_answers = sorted([a.strip().upper() for a in answers_to_check])

            return user_answers == correct_answers

        # --- FIX FOR FILL-IN-THE-BLANK ---
        # Ensure correct_answer is treated as a string even if it was stored as a list
        actual_correct = self.correct_answer
        if isinstance(actual_correct, list):
            actual_correct = "".join(actual_correct)
        
        return self.user_answer.strip().lower() == actual_correct.strip().lower()


# ===================================
# PDF Parsing
# ===================================

class PDFExamParser:
    def __init__(self, filepath):
        self.filepath = filepath

    def extract_text(self):
        doc = fitz.open(self.filepath)
        text = ""
        
        # Margin to ignore at top and bottom (in points; 72 pts = 1 inch)
        TOP_MARGIN = 70 
        BOTTOM_MARGIN = 60

        for page in doc:
            # Define the 'keep' area: 
            # (x0, y0) = (0, TOP_MARGIN) 
            # (x1, y1) = (page_width, page_height - BOTTOM_MARGIN)
            clip_rect = fitz.Rect(0, TOP_MARGIN, page.rect.width, page.rect.height - BOTTOM_MARGIN)
            
            # Extract text only from within that rectangle
            page_text = page.get_text("text", clip=clip_rect)

            # Still apply regex for any artifacts that might sit inside the clip area
            page_text = re.sub(r"^\s*\d+\s*$", "", page_text, flags=re.MULTILINE)
            
            text += page_text

        doc.close()
        return text


    def parse_questions(self) -> List[Question]:
        text = self.extract_text()
        text = text.replace('\r', '')

        lines = text.split('\n')

        questions = []
        current_block = []
        current_number = None

        for line in lines:
            stripped = line.strip()

            if stripped == "":
                continue

            question_match = re.match(r"QUESTION\s+(\d+)", stripped, re.IGNORECASE)
            if question_match:
                if current_block and current_number is not None:
                    questions.append(
                        self._build_question(current_number, "\n".join(current_block))
                    )
                    current_block = []

                current_number = int(question_match.group(1))
                continue

            if current_number is not None:
                current_block.append(stripped)

        if current_block and current_number is not None:
            questions.append(
                self._build_question(current_number, "\n".join(current_block))
            )

        return questions


    def _build_question(self, number: int, raw: str) -> Question:
        # 1. Extract Raw Answer (multiline safe)
        lines = raw.split("\n")
        raw_answer = ""
        answer_index = None

        for i, line in enumerate(lines):
            if line.strip().lower().startswith("answer"):
                answer_index = i
                break

        if answer_index is not None:
            answer_line = lines[answer_index]
            parts = answer_line.split(":", 1)
            if len(parts) > 1 and parts[1].strip():
                raw_answer = parts[1].strip()
            else:
                for j in range(answer_index + 1, len(lines)):
                    candidate = lines[j].strip()
                    if candidate:
                        raw_answer = candidate
                        break

        # 2. Clean Question Text (Remove "Answer:" lines)
        raw = re.sub(r"Answer:.*", "", raw, flags=re.IGNORECASE).strip()

        # 3. Detect MCQ options
        option_matches = re.findall(
            r"\b([A-Z])\.\s*(.+?)(?=\n[A-Z]\.|$)",
            raw,
            re.DOTALL
        )

        # 4. Initialize Question Attributes
        qtype = "fill"
        options = []
        question_text = raw.strip()
        max_selections = 1
        correct_answer = raw_answer

        if option_matches:
            qtype = "mcq"
            options = [opt.strip() for _, opt in option_matches]
            
            # Remove option text from the question body
            question_text = re.sub(
                r"\b[A-Z]\.\s*.+?(?=\n[A-Z]\.|$)",
                "",
                raw,
                flags=re.DOTALL
            ).strip()

            # 5. Detect Multi-selection (Catch "TWO", "three", etc.)
            limit_match = re.search(
                r"(?:choose|which|select)\s+([\w\d]+)", 
                raw, 
                flags=re.IGNORECASE
            )

            word_to_num = {
                "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10
            }

            if limit_match:
                # .strip(".,() ") removes the period from "two." or parentheses from "(two)"
                value = limit_match.group(1).lower().strip(".,() ")
                
                if value.isdigit():
                    max_selections = int(value)
                else:
                    # Now "two" (from "two.") will correctly match the dictionary
                    max_selections = word_to_num.get(value, 1)

        # 6. Normalize correct_answer and set max_selections
        if qtype == "mcq":
            # If it's a string, extract the letters (e.g. "CDE" -> ["C", "D", "E"])
            if isinstance(correct_answer, str):
                correct_answer = re.findall(r"[A-Z]", correct_answer)
            
            # --- NEW LOGIC: Trust the answer count ---
            if isinstance(correct_answer, list) and len(correct_answer) > 0:
                max_selections = len(correct_answer)
        else:
            # Fill-in-the-blank logic
            if isinstance(correct_answer, list):
                correct_answer = "".join(correct_answer)
            correct_answer = correct_answer.strip()
            max_selections = 1

        return Question(
            number=number,
            text=question_text,
            qtype=qtype,
            options=options,
            correct_answer=correct_answer,
            max_selections=max_selections # Now uses the counted value
        )


# ===================================
# Exam File Serializer
# ===================================

class ExamSerializer:

    @staticmethod
    def save(filepath: str, exam_title: str, questions: List[Question]):
        data = {
            "exam_title": exam_title,
            "version": 1,
            "questions": [asdict(q) for q in questions]
        }

        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)

    @staticmethod
    def load(filepath: str):
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)

        questions = []
        for q in data["questions"]:
            questions.append(
                Question(
                    number=q["number"],
                    text=q["text"],
                    qtype=q["qtype"],
                    options=q.get("options", []),
                    correct_answer=q.get("correct_answer", []),
                user_answer=q.get("user_answer"),
                    marked_for_review=q.get("marked_for_review", False),
                    max_selections=q.get("max_selections", 1)
                )
            )

        return data["exam_title"], questions

# ===================================
# GUI Application
# ===================================

class ExamApplication:

    def __init__(self, root):
        self.root = root
        self.root.title("Exam Suite Pro")
        self.root.geometry("1000x650")

        self.questions = []
        self.exam_title = "Untitled Exam"
        self.current_index = 0

        self.remaining_seconds = 0
        self.timer_running = False
        self.exam_mode = "secure"  # or "practice"

        self.create_main_menu()

        # Recovery check
        if os.path.exists(AUTOSAVE_FILE):
            if messagebox.askyesno("Recovery", "Recover previous exam session?"):
                self.exam_title, self.questions = ExamSerializer.load(AUTOSAVE_FILE)

    # ===============================
    # MAIN MENU
    # ===============================

    def create_main_menu(self):
        self.clear()

        tk.Label(self.root, text="Jeros Exam Suite Pro",
                 font=("Arial", 20, "bold")).pack(pady=20)

        tk.Button(self.root, text="Import from PDF", 
                  width=25, command=self.import_pdf).pack(pady=5)
                
        tk.Button(self.root, text="Load Exam File",
                  width=25, command=self.load_exam_file).pack(pady=5)

        tk.Button(self.root, text="Edit Exam", 
                  width=25, command=self.edit_exam).pack(pady=5)

        tk.Button(self.root, text="Run Exam",
                  width=25, command=self.configure_exam).pack(pady=5)

    # ===============================
    # IMPORT PDF
    # ===============================
    def import_pdf(self):
        filepath = filedialog.askopenfilename(filetypes=[("PDF Files", "*.pdf")])
        if not filepath:
            return

        parser = PDFExamParser(filepath)
        self.questions = parser.parse_questions()

        if not self.questions:
            messagebox.showerror("Error", "No questions found.")
            return

        self.exam_title = simpledialog.askstring("Exam Title", "Enter exam title:")
        # FIX: Default extension to .exam and allow both formats in dialog box
        save_path = filedialog.asksaveasfilename(
            defaultextension=".exam",
            filetypes=[("Exam Files", "*.exam"), ("JSON Files", "*.json")]
        )

        if save_path:
            ExamSerializer.save(save_path, self.exam_title, self.questions)
            messagebox.showinfo("Success", "Exam file created successfully.")

    # ===============================
    # LOAD EXAM
    # ===============================
    def load_exam_file(self):
        # FIX: Allow both .exam and .json to prevent file-hiding issues
        filepath = filedialog.askopenfilename(
            filetypes=[("Exam Files", "*.exam"), ("JSON Files", "*.json")]
        )
        if not filepath:
            return

        self.exam_title, self.questions = ExamSerializer.load(filepath)
        messagebox.showinfo("Loaded", f"Loaded exam: {self.exam_title}")

    # ===============================
    # EDIT EXAM
    # ===============================

    def edit_exam(self):
        if not self.questions:
            messagebox.showwarning("Warning", "Load or import an exam first.")
            return

        editor = tk.Toplevel(self.root)
        editor.title("Exam Editor")

        listbox = tk.Listbox(editor, width=100)
        listbox.pack()

        for q in self.questions:
            listbox.insert(tk.END, f"{q.number}. {q.text}")

        def edit_selected():
            index = listbox.curselection()
            if not index:
                return

            q = self.questions[index[0]]
            new_text = simpledialog.askstring("Edit Question", "Edit question text:", initialvalue=q.text)
            if new_text:
                q.text = new_text
                listbox.delete(index)
                listbox.insert(index, f"{q.number}. {q.text}")

        tk.Button(editor, text="Edit Selected Question", command=edit_selected).pack()

    # ===============================
    # CONFIGURE EXAM
    # ===============================

    def configure_exam(self):
        if not self.questions:
            messagebox.showwarning("Warning", "Load an exam first.")
            return

        mode = messagebox.askquestion(
            "Exam Mode",
            "Run in Practice Mode?\n\nYes = Practice\nNo = Secure Exam"
        )

        self.exam_mode = "practice" if mode == "yes" else "secure"

        if self.exam_mode == "secure":
            minutes = simpledialog.askinteger(
                "Exam Timer",
                "Enter exam duration (minutes):",
                minvalue=1
            )

            if not minutes:
                return

            self.remaining_seconds = minutes * 60
            self.timer_running = True
        else:
            self.timer_running = False
            self.current_index = 0

        for q in self.questions:
            q.user_answer = None
            q.marked_for_review = False

        import random

        shuffle = messagebox.askyesno(
            "Shuffle Questions",
            "Randomize question order?"
        )

        if shuffle:
            random.shuffle(self.questions)

        self.show_exam_screen()
        self.update_timer()

    # ===============================
    # TIMER
    # ===============================

    def update_timer(self):
        if not self.timer_running:
            return

        minutes = self.remaining_seconds // 60
        seconds = self.remaining_seconds % 60

        self.timer_label.config(
            text=f"Time Remaining: {minutes:02d}:{seconds:02d}"
        )

        if self.remaining_seconds <= 0:
            self.timer_running = False
            messagebox.showinfo("Time Up", "Time expired. Submitting exam.")
            self.review_marked_questions()
            return

        self.remaining_seconds -= 1
        self.root.after(1000, self.update_timer)

    def toggle_pause(self):
        self.timer_running = not self.timer_running
        if self.timer_running:
            self.update_timer()

    # ==============================
    # Progress Frame
    # ==============================
    def update_progress(self):
        if not hasattr(self, "progress_label"):
            return
        
        total = len(self.questions)

        answered = sum(
            1 for q in self.questions
            if q.user_answer not in (None, [], "")
        )

        marked = sum(
            1 for q in self.questions
            if getattr(q, "marked_for_review", False)
        )

        percent = int((answered / total) * 100) if total > 0 else 0

        self.progress_label.config(
            text=f"Question {self.current_index + 1}/{total} | "
                f"Answered: {answered} | "
                f"Marked: {marked} | "
                f"Progress: {percent}%"
        )

        self.progress_bar["maximum"] = total
        self.progress_bar["value"] = answered

    # ===============================
    # EXAM SCREEN
    # ===============================

    def show_exam_screen(self):
        self.clear()
        
        # 1. Top Header Frame
        top_frame = tk.Frame(self.root)
        top_frame.pack(fill="x", side="top", anchor="n") # Anchor to top

        # 2. Progress Frame
        self.progress_frame = tk.Frame(self.root)
        self.progress_frame.pack(fill="x", pady=5, side="top", anchor="n")

        self.progress_label = tk.Label(self.progress_frame, text="Progress: 0%", font=("Arial", 10, "bold"))
        self.progress_label.pack(side="left", padx=10)

        self.progress_bar = ttk.Progressbar(self.progress_frame, orient="horizontal", length=400, mode="determinate")
        self.progress_bar.pack(side="left", padx=10)

        # 3. Create main_frame FIRST (Define the variable)
        main_frame = tk.Frame(self.root)
        
        # 4. Pack it AFTER it is defined
        main_frame.pack(fill="both", expand=True, side="top", anchor="n")

        # 5. Sidebar and Content (Children of main_frame)
        # Sidebar setup (Scrollable)
        sidebar_container = tk.Frame(main_frame, width=120)
        sidebar_container.pack(side="left", fill="y")
        
        self.sidebar_canvas = tk.Canvas(sidebar_container, width=100, highlightthickness=0)
        self.sidebar_canvas.pack(side="left", fill="both", expand=True)
        
        scrollbar = tk.Scrollbar(sidebar_container, orient="vertical", command=self.sidebar_canvas.yview)
        scrollbar.pack(side="right", fill="y")
        self.sidebar_canvas.configure(yscrollcommand=scrollbar.set)
        
        self.sidebar = tk.Frame(self.sidebar_canvas)
        self.sidebar_canvas.create_window((0, 0), window=self.sidebar, anchor="nw")
        self.sidebar.bind("<Configure>", lambda e: self.sidebar_canvas.configure(scrollregion=self.sidebar_canvas.bbox("all")))

        # Content area
        self.content = tk.Frame(main_frame)
        self.content.pack(side="right", fill="both", expand=True)

        self.build_sidebar()
        self.display_question()

    # ===============================
    # SIDEBAR
    # ===============================

    def build_sidebar(self):
        for widget in self.sidebar.winfo_children():
            widget.destroy()

        tk.Label(self.sidebar, text="Questions",
                 font=("Arial", 12, "bold")).pack(pady=5)

        for idx, q in enumerate(self.questions):
            color = "white"

            if q.user_answer:
                color = "#b6fcb6"  # green
            if q.marked_for_review:
                color = "#fff3a3"  # yellow
            
            # --- ADD THIS: Highlight the active question in light blue ---
            if idx == self.current_index:
                color = "#add8e6"

            btn = tk.Button(
                self.sidebar,
                text=str(q.number),
                bg=color,
                width=8, # Slightly wider for better appearance
                command=lambda i=idx: self.jump_to_question(i)
            )
            btn.pack(pady=2, padx=10)

    def jump_to_question(self, index):
        self.save_current_answer()
        self.current_index = index
        self.display_question()
        self.build_sidebar()

    # ===============================
    # QUESTION DISPLAY
    # ===============================

    def display_question(self):
        for widget in self.content.winfo_children():
            widget.destroy()

        q = self.questions[self.current_index]

        # 1. FOOTER (Reserved at bottom)
        footer_frame = tk.Frame(self.content)
        footer_frame.pack(side="bottom", fill="x", pady=20)

        nav_left = tk.Frame(footer_frame)
        nav_left.pack(side="left", padx=20)
        tk.Button(nav_left, text="Previous", width=10, command=self.previous_question).pack(side="left", padx=5)
        tk.Button(nav_left, text="Next", width=10, command=self.next_question).pack(side="left", padx=5)
        if self.exam_mode == "practice":
            tk.Button(nav_left, text="Show Answer", width=12, command=self.show_answer).pack(side="left", padx=5)
        tk.Button(footer_frame, text="End Exam", width=10, command=self.end_exam_early).pack(side="right", padx=20)

        # 2. QUESTION WRAPPER (Pinned to TOP)
        self.question_wrapper = tk.Frame(self.content)
        self.question_wrapper.pack(side="top", fill="x", anchor="nw")

        # 3. QUESTION HEADER
        tk.Label(self.question_wrapper, text=f"Question {q.number}",
                 font=("Arial", 14, "bold")).pack(side="top", anchor="nw", padx=20, pady=(10, 5))

        # 4. QUESTION TEXT
        tk.Label(self.question_wrapper, text=q.text,
                 wraplength=800, justify="left", font=("Arial", 11)).pack(side="top", anchor="nw", padx=20, pady=10)

        # 5. OPTIONS AREA
        if q.qtype == "mcq":
            self.answer_vars = []
            
            # Shuffling Logic
            if not hasattr(q, "shuffled_options"):
                import random
                original_letters = [chr(65 + i) for i in range(len(q.options))]
                paired = list(zip(original_letters, q.options))
                random.shuffle(paired)
                q.shuffled_options = []
                q.remapped_correct = []
                for index, (orig_letter, option) in enumerate(paired):
                    new_letter = chr(65 + index)
                    q.shuffled_options.append((new_letter, option))
                    if orig_letter in q.correct_answer:
                        q.remapped_correct.append(new_letter)

            if q.max_selections == 1:
                self.radio_var = tk.StringVar(value=q.user_answer if q.user_answer else "")
                for letter, option in q.shuffled_options:
                    tk.Radiobutton(self.question_wrapper, text=f"{letter}. {option}", 
                                   variable=self.radio_var, value=letter, 
                                   wraplength=750, justify="left", anchor="w").pack(side="top", anchor="nw", padx=40, pady=2)
            else:
                for letter, option in q.shuffled_options:
                    is_sel = True if q.user_answer and letter in q.user_answer.split(",") else False
                    var = tk.BooleanVar(value=is_sel)
                    tk.Checkbutton(self.question_wrapper, text=f"{letter}. {option}", 
                                   variable=var, wraplength=750, justify="left", anchor="w").pack(side="top", anchor="nw", padx=40, pady=2)
                    self.answer_vars.append((letter, var))

        # --- ADDED: FILL-IN-THE-BLANK SECTION (Fixes Question 125) ---
        elif "fill" in q.qtype.lower():
            # Create the entry field
            self.answer_entry = tk.Entry(self.question_wrapper, width=60, font=("Arial", 11))
            self.answer_entry.pack(side="top", anchor="nw", padx=40, pady=20)
            
            # Put previous answer back in if it exists
            if q.user_answer:
                self.answer_entry.insert(0, q.user_answer)
            
            # Focus the cursor automatically
            self.answer_entry.focus_set()

        # 6. REVEAL LABEL (Yellow Box)
        self.reveal_label = tk.Label(self.question_wrapper, text="", fg="black", bg="#fffde7", 
                                     font=("Arial", 10, "bold"), justify="left", anchor="w",
                                     padx=10, pady=10, borderwidth=1, relief="solid")

        self.update_progress()


    # ===============================
    # NAVIGATION
    # ===============================

    def save_current_answer(self):
        q = self.questions[self.current_index]

        if q.qtype == "mcq":
            # SINGLE CHOICE
            if q.max_selections == 1:
                # Use getattr to safely check if radio_var exists
                var = getattr(self, "radio_var", None)
                if var:
                    selected = var.get()
                    q.user_answer = selected if selected else None

            # MULTI SELECT
            else:
                # Ensure answer_vars exists and isn't empty
                if hasattr(self, "answer_vars") and self.answer_vars:
                    selected = [letter for letter, var in self.answer_vars if var.get()]
                    
                    if len(selected) > q.max_selections:
                        messagebox.showwarning(
                            "Selection Limit",
                            f"You may only choose {q.max_selections} option(s)."
                        )
                        return
                    q.user_answer = ",".join(selected) if selected else None

        # --- FILL-IN-THE-BLANK (Fixes Question 73) ---
        elif q.qtype == "fill":
            # Ensure answer_entry exists before getting text
            if hasattr(self, "answer_entry"):
                val = self.answer_entry.get().strip()
                q.user_answer = val if val else None

        # Autosave
        ExamSerializer.save(
            AUTOSAVE_FILE,
            self.exam_title,
            self.questions
        )


    def next_question(self):
        # 1. Capture current input before moving or revealing
        self.save_current_answer()
        q = self.questions[self.current_index]

        if self.exam_mode == "practice":
            # Check if answer is incorrect AND we haven't shown the reveal box yet
            if not self.is_current_answer_correct() and not getattr(q, "review_shown", False):
                
                # Handle Visual Highlights for MCQs (Turning correct row green)
                if q.qtype == "mcq":
                    self.highlight_correctness()

                # --- FIX: Use remapped letters for shuffled questions ---
                # This ensures the box says "A" if the original "B" moved to "A"
                correct_val = getattr(q, "remapped_correct", q.correct_answer)
                
                if isinstance(correct_val, list):
                    # Join with commas for MCQ (A, B) but nothing for fill-in-the-blank words
                    join_char = ", " if q.qtype == "mcq" else ""
                    display_text = join_char.join(correct_val)
                else:
                    display_text = correct_val

                # Update the yellow box text and make it visible
                self.reveal_label.config(text=f"Answer: {display_text}")
                self.reveal_label.pack(fill="x", padx=20, pady=20)
                
                # Mark as shown so the next click moves forward
                q.review_shown = True
                return  # Stay on current question

        # 2. Otherwise move forward (on second click or if answer was correct)
        if self.current_index < len(self.questions) - 1:
            self.current_index += 1
            
            # Important: Reset the flag for the NEW question only 
            # so it can be revealed if the user gets this one wrong too
            self.questions[self.current_index].review_shown = False
            
            self.display_question()
            self.build_sidebar()

    def previous_question(self):
        self.save_current_answer()
        if self.current_index > 0:
            self.current_index -= 1
        self.display_question()
        self.build_sidebar()

    def highlight_correctness(self):
        q = self.questions[self.current_index]
        # Use remapped letters if they exist from shuffling
        correct_letters = getattr(q, "remapped_correct", q.correct_answer)
        if isinstance(correct_letters, str):
            correct_letters = [correct_letters]

        # Look through widgets in the new wrapper frame
        for widget in self.question_wrapper.winfo_children():
            if isinstance(widget, (tk.Radiobutton, tk.Checkbutton)):
                # Get the letter (the 'value' of the button)
                # Note: For Checkbuttons, you might need to check the associated letter
                # based on how you stored them in self.answer_vars
                
                # Check Radiobuttons
                if isinstance(widget, tk.Radiobutton):
                    val = widget.cget("value")
                    if val in correct_letters:
                        widget.configure(selectcolor="#b6fcb6", bg="#b6fcb6") # Green
                    elif val == self.radio_var.get():
                        widget.configure(selectcolor="#ffcccc", bg="#ffcccc") # Red
                
                # Check Checkbuttons
                elif isinstance(widget, tk.Checkbutton):
                    # Find the letter for this specific checkbutton
                    for letter, var in self.answer_vars:
                        # This matches the button text to our list
                        if widget.cget("text").startswith(letter):
                            if letter in correct_letters:
                                widget.configure(selectcolor="#b6fcb6", bg="#b6fcb6")
                            elif var.get():
                                widget.configure(selectcolor="#ffcccc", bg="#ffcccc")

    def is_current_answer_correct(self):
        q = self.questions[self.current_index]

        if not q.user_answer:
            return False

        # Fill-in questions
        if q.qtype == "fill":
            return str(q.user_answer).strip().lower() == \
                str(q.correct_answer).strip().lower()

        # MCQ / multi-select
        correct = getattr(q, "remapped_correct", q.correct_answer)

        # Multiple correct answers
        if isinstance(correct, list):
            user = sorted(q.user_answer.split(","))
            return sorted(correct) == user

        # Single correct answer
        return q.user_answer == correct


    # ===============================
    # ANSWER DISPLAY (Practice Mode)
    # ===============================

    def show_answer(self):
        q = self.questions[self.current_index]
        if q.qtype == "fill":
            messagebox.showinfo("Correct Answer", str(q.correct_answer))
        else:
            correct = getattr(q, "remapped_correct", str(q.correct_answer))
            messagebox.showinfo("Correct Answer", ", ".join(correct))

    # ===============================
    # END / REVIEW
    # ===============================

    def end_exam_early(self):
        confirm = messagebox.askyesno("End Exam", "End exam now?")
        if confirm:
            self.review_marked_questions()

    def review_marked_questions(self):
        self.save_current_answer()
        self.timer_running = False
        self.clear()

        marked = [q for q in self.questions if q.marked_for_review]

        tk.Label(self.root, text="Review Marked Questions",
                 font=("Arial", 16, "bold")).pack(pady=10)

        if not marked:
            tk.Label(self.root, text="No questions marked.").pack()
        else:
            for q in marked:
                tk.Label(self.root,
                         text=f"Question {q.number}",
                         font=("Arial", 12)).pack()

        tk.Button(self.root, text="Submit Exam",
                  command=self.show_results).pack(pady=15)

    # ===============================
    # RESULTS
    # ===============================
    def show_results(self):
        self.clear()
        
        score = sum(q.is_correct() for q in self.questions)
        total = len(self.questions)
        percent = (score / total) * 100 if total > 0 else 0
        
        # FIX: Scale the score consistently to a 1000-point maximum system
        scaled_score = int(percent * 10)
        passing_score = 800  
        max_score = 1000

        # Header Section
        tk.Label(self.root, text="Examination Score Report", font=("Arial", 16, "bold")).pack(pady=(20, 5))
        tk.Label(self.root, text=self.exam_title, font=("Arial", 12, "bold")).pack()
        
        # Dynamic Meta Data (Candidate, Date, etc.)
        from datetime import datetime

        meta_frame = tk.Frame(self.root)
        meta_frame.pack(pady=10)

        current_date = datetime.now().strftime("%Y-%m-%d")
        current_time = datetime.now().strftime("%H:%M")

        tk.Label(meta_frame, text=f"CANDIDATE: Examinee\nDATE: {current_date}\nEXAM: {self.exam_title}", justify="left").pack(side="left", padx=20)
        tk.Label(meta_frame, text=f"TIME: {current_time}\nELAPSED TIME: N/A", justify="left").pack(side="left", padx=20)

        # Bar Chart Section
        chart_canvas = tk.Canvas(self.root, width=500, height=100, bg="white", highlightthickness=1, highlightbackground="gray")
        chart_canvas.pack(pady=10)
        
        # Draw Background Grid
        for i in range(0, 1001, 250):
            x = (i / 1000) * 500
            chart_canvas.create_line(x, 0, x, 100, fill="lightgray")
            chart_canvas.create_text(x, 90, text=str(i), font=("Arial", 8))

        # Required Score Bar (Blue)
        req_width = (passing_score / max_score) * 500
        chart_canvas.create_rectangle(0, 20, req_width, 40, fill="blue", outline="")
        chart_canvas.create_text(5, 30, text="Required Score", anchor="w", fill="white", font=("Arial", 8, "bold"))
        
        # FIX: Correct evaluation conditions for color mapping and visual widths
        score_color = "green" if scaled_score >= passing_score else "red"
        your_width = (scaled_score / max_score) * 500
        chart_canvas.create_rectangle(0, 50, your_width, 70, fill=score_color, outline="")
        chart_canvas.create_text(5, 60, text="Your Score", anchor="w", fill="white", font=("Arial", 8, "bold"))

        # FIX: Align summary text evaluation with standard passing limits
        is_passing = scaled_score >= passing_score
        summary_text = f"Passing Score: {passing_score}/1000    Your Score: {scaled_score}/1000    Grade: {'Pass' if is_passing else 'Fail'}"
        tk.Label(self.root, text=summary_text, font=("Arial", 10, "bold")).pack(pady=5)

        # --- SCROLLABLE INCORRECT ANSWERS LOG ---
        log_label = tk.Label(self.root, text="Incorrect Answers Detail", font=("Arial", 12, "bold"))
        log_label.pack(pady=(20, 5))

        # Setup scrollable area
        container = tk.Frame(self.root)
        container.pack(fill="both", expand=True, padx=20, pady=10)
        
        canvas = tk.Canvas(container)
        scrollbar = tk.Scrollbar(container, orient="vertical", command=canvas.yview)
        scrollable_frame = tk.Frame(canvas)

        scrollable_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        # List all incorrect questions
        incorrect_questions = [q for q in self.questions if not q.is_correct()]
        
        for q in incorrect_questions:
            frame = tk.Frame(scrollable_frame, pady=5)
            frame.pack(fill="x")
            
            # Format answers for display
            your_ans = q.user_answer if q.user_answer else "None"
            
            # Use remapped letters if they exist for MCQs
            correct_val = getattr(q, "remapped_correct", q.correct_answer)
            if isinstance(correct_val, list):
                join_char = ", " if q.qtype == "mcq" else ""
                correct_ans = join_char.join(correct_val)
            else:
                correct_ans = correct_val

            tk.Label(frame, text=f"Q{q.number}: {q.text[:80]}...", font=("Arial", 9, "italic"), wraplength=700, justify="left").pack(anchor="w")
            tk.Label(frame, text=f"   Your Answer: {your_ans}", fg="red", font=("Arial", 9, "bold")).pack(anchor="w")
            tk.Label(frame, text=f"   Correct Answer: {correct_ans}", fg="darkgreen", font=("Arial", 9, "bold")).pack(anchor="w")
            tk.Frame(frame, height=1, bg="lightgray").pack(fill="x", pady=5)

        # Footer Buttons
        btn_frame = tk.Frame(self.root)
        btn_frame.pack(pady=20)
        tk.Button(btn_frame, text="Retake", command=self.create_main_menu).pack(side="left", padx=10)
        tk.Button(btn_frame, text="Exit", command=self.root.quit).pack(side="left", padx=10)


    # ===============================
    # UTIL
    # ===============================

    def clear(self):
        for widget in self.root.winfo_children():
            widget.destroy()


# ===================================
# Entry Point
# ===================================

if __name__ == "__main__":
    root = tk.Tk()
    app = ExamApplication(root)
    root.mainloop()
