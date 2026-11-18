import os

from locust import HttpUser, between, task


class Reader(HttpUser):
    wait_time = between(0.5, 2)

    def on_start(self):
        r = self.client.post("/api/v1/auth/login", json={"email": os.environ["LOCUST_EMAIL"], "password": os.environ["LOCUST_PASSWORD"]})
        self.client.headers["Authorization"] = "Bearer " + r.json()["access_token"]

    @task(5)
    def employees(self):
        self.client.get("/api/v1/employees?page_size=20", name="/employees")

    @task(3)
    def payslip(self):
        self.client.get("/api/v1/payslips/EMP-0002/PR-2025-04", name="/payslip")

    @task(2)
    def trial_balance(self):
        self.client.get("/api/v1/reports/trial-balance", name="/trial-balance (cached)")

    @task(1)
    def health(self):
        self.client.get("/health")
