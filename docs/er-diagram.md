# ER diagram (LedgerForge, Phase 1)

Generated from the SQLAlchemy models in `app/models.py`. GitHub draws the diagram below by itself.
PK = primary key, FK = foreign key, UK = unique. In the PNG a `?` after a column name means it may be empty (NULL). `employees.manager_id` points back at `employees` (a manager is just another employee).

```mermaid
erDiagram
    departments {
        string department_id PK
        string department_name
        string cost_center
        string description
    }
    salary_components {
        string component_id PK
        string component_name
        string component_type
        string taxable
        string calculation_rule
        string is_fixed
    }
    roles {
        string role_id PK
        string department_id FK
        string role_title
        int level
        string grade
        decimal band_min_annual
        decimal band_mid_annual
        decimal band_max_annual
        string overtime_eligible
        int band_year
    }
    employees {
        string employee_id PK
        string first_name
        string last_name
        string full_name
        string work_email UK
        string gender
        date date_of_birth
        date hire_date
        date exit_date
        string employment_status
        string employment_type
        string department_id FK
        string role_id FK
        string manager_id FK
        string work_location
        string work_mode
        string highest_education
        decimal prior_experience_years
        int career_gap_months
        decimal commute_distance_km
        string pf_applicable
        string esi_applicable
        int notice_period_days
        date resignation_date
        string exit_type
        string exit_reason
        date created_at
    }
    employee_assignments {
        string assignment_id PK
        string employee_id FK
        date effective_from
        date effective_to
        string department_id FK
        string role_id FK
        int job_level
        string manager_id FK
        string change_reason
    }
    salary_revisions {
        string revision_id PK
        string employee_id FK
        date effective_from
        string revision_reason
        decimal previous_annual_fixed
        decimal new_annual_fixed
        decimal pct_change
        string role_id_after FK
        string approved_by
        date created_at
    }
    salary_structures {
        string structure_id PK
        string employee_id FK
        string component_id FK
        string component_name
        string component_type
        decimal monthly_amount
        date effective_from
        date effective_to
        string revision_id FK
    }
    departments ||--o{ roles : "department_id"
    departments ||--o{ employees : "department_id"
    employees o|--o{ employees : "manager_id"
    roles ||--o{ employees : "role_id"
    departments ||--o{ employee_assignments : "department_id"
    employees ||--o{ employee_assignments : "employee_id"
    employees o|--o{ employee_assignments : "manager_id"
    roles ||--o{ employee_assignments : "role_id"
    roles o|--o{ salary_revisions : "role_id_after"
    employees ||--o{ salary_revisions : "employee_id"
    employees ||--o{ salary_structures : "employee_id"
    salary_components ||--o{ salary_structures : "component_id"
    salary_revisions ||--o{ salary_structures : "revision_id"
```

Image version: `docs/er-diagram.png`

![ER diagram](er-diagram.png)
