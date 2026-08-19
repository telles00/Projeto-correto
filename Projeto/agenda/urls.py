from django.urls import path
from . import views

app_name = "agenda"

urlpatterns = [
    path("", views.HomeView.as_view(), name="dashboard"),
    path("signup/", views.SignUpView.as_view(), name="signup"),
    path("mine/", views.MyAppointmentsView.as_view(), name="my_appointments"),
    path("mine/agendar/", views.PatientBookAppointmentView.as_view(), name="patient_book_appointment"),
    path("doctor/", views.DoctorAppointmentsView.as_view(), name="doctor_appointments"),
    path("doctor/pacientes/", views.PatientListView.as_view(), name="patient_list"),
    path("doctor/pacientes/agendar/", views.BookAppointmentForDoctorView.as_view(), name="doctor_book_appointment"),
    path("doctors/", views.DoctorListView.as_view(), name="doctor_list"),
    path("doctors/<int:pk>/book/", views.BookAppointmentView.as_view(), name="book_appointment"),
    path("<int:pk>/reschedule/", views.RescheduleAppointmentView.as_view(), name="reschedule"),
    path("<int:pk>/cancel/", views.CancelAppointmentView.as_view(), name="cancel"),
    path("<int:pk>/complete/", views.MarkCompleteView.as_view(), name="mark_complete"),
    path("mine/perfil/", views.PatientProfileView.as_view(), name="patient_profile"),
    path("doctor/disponibilidade/", views.DoctorAvailabilityView.as_view(), name="doctor_availability"),
    path("doctor/disponibilidade/<int:pk>/excluir/", views.DeleteAvailabilityView.as_view(), name="delete_availability"),
    path("api/horarios/", views.AvailableSlotsView.as_view(), name="available_slots"),
]