# Báo cáo cá nhân — Day18 Track3: Memory Systems for AI Agent

## Thông tin và cách tái hiện

- Họ và tên: Nguyen Van Minh
- MSSV: 2A202603551
- Repo: https://github.com/killy-mv/K5-L3A-Track3-Day18-NguyenVanMinh-2A202603551-MemorySystems4Agent
- Commit nền: fab9df1fdb1654067011e421e7fe56078792d5dc. Code kiểm thử là bản working tree chưa commit; cần cập nhật commit bài làm sau khi commit.
- Môi trường: Windows, Python 3.15.2, virtual environment .venv, dependencies trong lab/config/requirements.txt. Core offline.

Lệnh tái hiện từ root (sau khi khôi phục mọi file đề về bản phát hành):

```bash
python -m venv .venv
source .venv/Scripts/activate
python -m pip install -r lab/config/requirements.txt
python lab/tools/check_frozen.py
python lab/tools/test_lab.py lab/tests/autograder -q
python lab/tools/test_lab.py lab/tests/student -q
python lab/tools/test_lab.py -q
python lab/src/benchmark.py
python lab/src/benchmark.py
```

## Thiết kế CP1–CP3

- Short-term: Baseline giữ message user/assistant trong SessionState; khoá lịch sử là cặp user_id/thread_id. Trích lại fact từ message của user trong thread, không đọc profile.
- Persistent: UserProfileStore lưu Markdown UTF-8 (mỗi user một User.md); ID được mã hóa hex, từ chối đường dẫn không an toàn và kiểm tra containment. CRUD đọc lại qua instance mới; edit chỉ thay lần xuất hiện đầu. Advanced ghi các field ổn định dạng key-value, ưu tiên cập nhật mới và giữ ghi chú ngoài schema.
- Compact: CompactMemoryManager đo summary và message hiện có; khi vượt ngưỡng và có message cũ, chuyển phần cũ vào summary, giữ nguyên recent messages. Summary hợp nhất fact từ lần nén trước và ghi chú ngắn có giới hạn. Counter tăng khi có phần lịch sử được nén; không coi threshold là trần cứng.
- Estimator: ceil(len(text.strip()) / 4), chuỗi rỗng hoặc chỉ có khoảng trắng trả 0. Cùng estimator cho hai agent, không phải tokenizer của LLM thật.
- Correction/nhiễu: extract_profile_updates dùng regex, Unicode chuẩn hóa, tách câu; bỏ câu hỏi, nhận mệnh đề khẳng định mới sau đính chính, tránh nhận nơi đi họp/câu đùa. Profile mới ưu tiên hơn fact cũ trong lịch sử. Giới hạn: có thể bỏ sót diễn đạt không nằm trong heuristic hoặc trích nhầm sở thích/nghề nghiệp.
- AdvancedAgent đọc profile, summary, recent theo luồng cập nhật profile, append user, đo prompt, trả lời offline, append assistant, cập nhật counter. Dùng chung chính sách offline_answer với Baseline để khác biệt chính nằm ở phạm vi bộ nhớ.

## Hai bảng benchmark CP4

## Standard
Conversations: 10 | Training turns: 101 | Recall questions: 14
| Agent    | Agent tokens only   | Prompt tokens processed   | Cross-session recall   | Response quality   | Memory growth (bytes)   | Compactions   |
|----------|---------------------|---------------------------|------------------------|--------------------|-------------------------|---------------|
| Baseline | 2884                | 13020                     | 0.0000                 | 0.0000             | 0                       | 0             |
| Advanced | 3063                | 19902                     | 0.7857                 | 4.1369             | 266                     | 0             |

## Long-Context Stress
Conversations: 1 | Training turns: 16 | Recall questions: 3
| Agent    | Agent tokens only   | Prompt tokens processed   | Cross-session recall   | Response quality   | Memory growth (bytes)   | Compactions   |
|----------|---------------------|---------------------------|------------------------|--------------------|-------------------------|---------------|
| Baseline | 2722                | 22594                     | 0.0000                 | 0.0000             | 0                       | 0             |
| Advanced | 2791                | 8546                      | 0.5000                 | 2.9167             | 303                     | 12            |

Nguồn: lab/results/benchmark.txt, sinh từ benchmark.py. Hai lần chạy state tạm độc lập cho kết quả trùng nhau.

Recall: chuẩn hóa Unicode NFC và casefold; mỗi câu được 1 nếu đủ tất cả chuỗi kỳ vọng, 0.5 nếu có một phần, 0 nếu không có hoặc danh sách kỳ vọng rỗng. Lấy trung bình trên các câu recall.

Quality = 5 × (số chuỗi kỳ vọng xuất hiện / số chuỗi kỳ vọng), bằng 0 nếu danh sách rỗng; lấy trung bình theo câu recall. Đây chỉ là proxy độ phủ fact, không phải đánh giá ngữ nghĩa độc lập.

Agent tokens only là tổng user + assistant của mọi lượt (bao gồm recall). Prompt tokens processed là tổng context tại mỗi lượt; Baseline dùng lịch sử thread, Advanced dùng profile + summary + recent, bao gồm message hiện tại đúng một lần. Memory growth là chênh lệch tổng byte các profile trước/sau suite. Compactions cộng trên các thread training và recall. Recall chạy ngay sau từng conversation, từng câu có một thread mới. Agent chỉ nhận message; expected_contains chỉ dùng trong scoring. Tách state riêng từng agent và suite bằng TemporaryDirectory.

## Phân tích và test CP5

- Standard: Baseline không nhớ qua phiên (0), Advanced đạt 0.7857 recall và 4.1369/5 quality. Prompt tăng từ 13.020 lên 19.902 (+52,86%) vì đọc profile ở mỗi lượt, không có compact trong suite ngắn.
- Stress: Advanced đạt recall 0.5, quality 2.9167/5; 12 compaction, prompt giảm từ 22.594 xuống 8.546 (-62,18%). Agent tokens chỉ tăng nhẹ do câu trả lời recall chứa fact. Đây là trade-off giữa overhead profile và giảm lịch sử lặp lại.
- Memory growth: Baseline 0 byte; Advanced 266 byte Standard và 303 byte Stress. Key-value có giới hạn số field, ghi đè correction giúp tránh tích lũy vô hạn fact cũ, nhưng có thể mất chi tiết và không bảo đảm nhớ mọi loại fact. Summary giữ fact có cấu trúc và ghi chú giới hạn, có thể mất ngữ cảnh dài.
- Recall dưới 100%: heuristic còn bỏ sót fact/cách hỏi; string matching không phát hiện chắc chắn câu trả lời phủ định hay chứa cả fact cũ và mới. Không suy diễn điểm số này thành chất lượng LLM hoặc chi phí hóa đơn.
- Bốn test trong lab/tests/student/test_agents.py kiểm tra CRUD và isolation, nhiều lần compact vẫn giữ tên/recent và giảm context, recall sau restart + correction + user isolation, và prompt load/token accounting của hội thoại dài. Các ca bổ sung sử dụng tên/địa điểm giả lập ngoài bộ câu hỏi recall.
- Lỗi đã gặp khi sinh code CP1: escape ký tự xuống dòng và word boundary trong regex dẫn đến SyntaxError/regex sai. Sửa chuỗi nguồn, chạy lại CP1: 11 test pass.
- Bằng chứng: lab/results/pytest-core.txt (27 passed), lab/results/pytest-student.txt (4 passed); toàn bộ 51 passed. Ban đầu docs/RULES.md bị thay đổi nên kiểm thử được thực hiện trên bản sao tạm có đề gốc và code giống working tree. Sau khi người dùng khôi phục RULES.md, ngày 02/12/2026 đã chạy lại trực tiếp trong repo chính: FROZEN OK 39/39, core 27/27, student 4/4, toàn bộ 51/51; benchmark chạy hai lần cho kết quả trùng nhau. Ba log đã được cập nhật từ lần chạy trực tiếp. Không sửa manifest hoặc autograder.
- Dấu vân tay code/test đã chạy (SHA-256):
- lab/src/memory_store.py: 07036ea2aec89188ae761b6b4ba30ea63e3450803523676f8e0e8c583c25a347
- lab/src/agent_baseline.py: 06225255fee08b04edd36ab9ddb4cba75e75e4ee233f241c9c814da64aec7271
- lab/src/agent_advanced.py: ddaea346bd5b2fdcf8f7cfa908f634d16391bf07760c71e1fbec7b87972b68c1
- lab/src/benchmark.py: b4167ef64e32edac1aa190bd3681d959d124d2a3858383974b7cc84fee70412c
- lab/tests/student/test_agents.py: 8c0968e47ea79a19c8144cf5dabab6e70105347015d2fdc15d227bda173d408d

## Bonus và tự đánh giá

Không thực hiện bonus confidence threshold, memory decay hoặc live mode; B1–B3: 0/10. Dự kiến phạm vi kỹ thuật được triển khai: C1 5, C2 10, C3 15, C4 10, C5 15, C6 10, C7 10, C8 10, C9 5, C10 tối đa 10. Đây là đối chiếu phạm vi rubric (tối đa 100), không phải điểm tự chấm đã được xác nhận; C10 còn thiếu xác nhận commit bài làm và cần người học tự đánh giá/giải thích từng tiêu chí. Không khẳng định đạt 100 điểm.