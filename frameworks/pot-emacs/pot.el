;;; pot.el --- An HTCPCP coffee pot (RFC 2324) in Emacs Lisp  -*- lexical-binding: t; -*-

;; The December Hackathon's test: https://http-arena.com/hackathon/guide/
;;
;; A batch Emacs listens on port 8080 with `make-network-process'.  Each
;; connection's filter keeps what has arrived that is not yet a whole request,
;; answers every whole request, and writes the answers with
;; `process-send-string'.  Connections stay open for the next request.
;;
;; Emacs waits on its connections with select(), so one Emacs holds fewer than
;; FD_SETSIZE (1024) of them.  run.sh starts one Emacs per CPU on a single
;; listening socket, which each takes over with `:use-external-socket'.

(defconst pot-menu
  '("Cream" "Half-and-half" "Whole-milk" "Part-Skim" "Skim" "Non-Dairy"
    "Vanilla" "Almond" "Raspberry" "Chocolate" "Whisky" "Rum" "Kahlua" "Aquavit")
  "RFC 2324, section 2.2.2.1: the additions a pot knows, in the RFC's order.")

(defconst pot-alcohol '("Whisky" "Rum" "Kahlua" "Aquavit")
  "The additions that make a cup unsafe.")

(defconst pot-schemes
  '("koffie" "q%C3%A6hv%C3%A6" "%D9%82%D9%87%D9%88%D8%A9" "akeita" "koffee"
    "kahva" "kafe" "caf%C3%E8" "%E5%92%96%E5%95%A1" "kava" "k%C3%A1va" "kaffe"
    "coffee" "kafo" "kohv" "kahvi" "%4Baffee" "%CE%BA%CE%B1%CF%86%CE%AD"
    "%E0%A4%95%E0%A5%8C%E0%A4%AB%E0%A5%80" "%E3%82%B3%E3%83%BC%E3%83%92%E3%83%BC"
    "%EC%BB%A4%ED%94%BC" "%D0%BA%D0%BE%D1%84%D0%B5" "%E0%B8%81%E0%B8%B2%E0%B9%81%E0%B8%9F")
  "RFC 2324, section 3: the coffee URI schemes, byte for byte, mistakes included.")

(defun pot--pot (target)
  "The number of the pot TARGET names, or nil.
TARGET is /pot-N, or <coffee-scheme>://<host>/pot-N."
  (let ((path target))
    (unless (eq (aref target 0) ?/)
      (let ((sep (string-search "://" target)))
        (setq path (and sep
                        (member (substring target 0 sep) pot-schemes)
                        (let ((slash (string-search "/" target (+ sep 3))))
                          (and slash (substring target slash)))))))
    (and path
         (string-match "\\`/pot-\\([0-9]+\\)\\'" path)
         (string-to-number (match-string 1 path)))))

(defun pot--additions (value)
  "Accept-Additions VALUE as ((NAME . Q) ...), in the order they were asked for."
  (let (adds)
    (dolist (item (split-string value "," t "[ \t]+"))
      (let ((parts (split-string item ";" nil "[ \t]+"))
            (q 1))
        (dolist (param (cdr parts))
          (when (string-match "\\`q[ \t]*=[ \t]*" param)
            (setq q (string-to-number (substring param (match-end 0))))))
        (push (cons (car parts) q) adds)))
    (nreverse adds)))

(defun pot--response (status safe body &optional header)
  "An HTTP/1.1 response with STATUS and BODY.
It carries a Safe header when SAFE is non-nil, and HEADER, a header line
with its CRLF, when that is non-nil."
  (concat "HTTP/1.1 " status "\r\nContent-Type: text/plain\r\n"
          (and safe "Safe: ") safe (and safe "\r\n") header
          "Content-Length: " (number-to-string (length body)) "\r\n\r\n" body))

(defun pot--answer (head body)
  "The response to a request: HEAD is its request line and headers, BODY its body."
  (if (not (string-match "\\`\\([^ \r\n]+\\) \\([^ \r\n]+\\) HTTP/1\\.[01]\r\n" head))
      (pot--response "400 Bad Request" nil "bad request")
    (let ((method (match-string 1 head))
          (pot (pot--pot (match-string 2 head))))
      (cond
       ((not (member method '("BREW" "POST")))
        (pot--response "405 Method Not Allowed" nil "BREW or POST" "Allow: BREW, POST\r\n"))
       ((null pot) (pot--response "404 Not Found" nil "no such pot"))
       ((zerop pot) (pot--response "418 I'm a teapot" nil "short and stout"))
       (t
        (let ((adds (and (string-match "\r\naccept-additions:[ \t]*\\([^\r\n]*\\)" head)
                         (pot--additions (match-string 1 head))))
              (safe "if-user-awake")
              (wanted nil))
          (if (catch 'off-menu
                (dolist (add adds)
                  (unless (member (car add) pot-menu)
                    (throw 'off-menu t))
                  (when (> (cdr add) 0)
                    (push add wanted)
                    (when (member (car add) pot-alcohol)
                      (setq safe "no"))))
                nil)
              (pot--response "406 Not Acceptable" nil (mapconcat #'identity pot-menu ", "))
            (pot--response
             "200 OK" safe
             (cond ((string= body "stop") "stopped")
                   ;; `sort' is stable: equal weights keep the order they were asked in
                   (wanted (mapconcat #'car (sort (nreverse wanted)
                                                  (lambda (a b) (> (cdr a) (cdr b))))
                                      ", "))
                   (t "black"))))))))))

(defun pot--filter (proc chunk)
  "Answer every whole request PROC has sent, CHUNK the latest of it; keep the rest."
  (let* ((pending (process-get proc 'pot-pending))
         (data (if pending (concat pending chunk) chunk))
         (size (length data))
         (pos 0)
         (answers nil))
    (catch 'partial
      (while (< pos size)
        (let ((end (string-search "\r\n\r\n" data pos)))
          (unless end (throw 'partial nil))
          (let* ((head (substring data pos (+ end 2)))
                 (from (+ end 4))
                 (to (+ from (if (string-match "\r\ncontent-length:[ \t]*\\([0-9]+\\)" head)
                                 (string-to-number (match-string 1 head))
                               0))))
            (when (> to size) (throw 'partial nil))
            (push (pot--answer head (substring data from to)) answers)
            (setq pos to)))))
    (when (or pending (< pos size))
      (process-put proc 'pot-pending (and (< pos size) (substring data pos))))
    (when answers
      (condition-case nil
          (process-send-string proc (if (cdr answers)
                                        (apply #'concat (nreverse answers))
                                      (car answers)))
        ;; the client went away: drop the connection
        (error (delete-process proc))))))

(defun pot--sweep ()
  "Drop the closed connections from Emacs's process list.
Emacs drops them when it finds no input waiting, which never happens under
steady load, and every wait for input walks the whole list: without this a
worker fell from 50,000 answers a second to 8,500 within eight seconds.
`delete-process' on one closed connection drops every one."
  (catch 'done
    (dolist (proc (process-list))
      (when (memq (process-status proc) '(closed failed))
        (delete-process proc)
        (throw 'done nil)))))

(defun pot-serve ()
  "Brew on port 8080 until killed."
  (setq gc-cons-threshold (* 64 1024 1024)
        process-error-pause-time 0)         ; an error in a filter must not stall the pot
  (setq-default case-fold-search t)         ; header names match in any case
  (make-network-process :name "pot" :server 4096 :host "0.0.0.0" :service 8080
                        :family 'ipv4 :coding 'binary
                        ;; the socket run.sh's socket-activate opened, when there is one
                        :use-external-socket t
                        :filter #'pot--filter :sentinel #'ignore)
  ;; A timer, because under steady load `accept-process-output' never returns
  ;; to the loop below, while timers still run in its wait.  A worker closes
  ;; some 3,000 connections a second, so a few dozen at most stay listed.
  (run-at-time 0.02 0.02 #'pot--sweep)
  (while t
    (accept-process-output nil 1)))

(pot-serve)

;;; pot.el ends here
