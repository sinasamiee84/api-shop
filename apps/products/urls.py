from django.urls import path
from rest_framework.routers import DefaultRouter
from . import views

app_name = 'products'
router = DefaultRouter()
router.register(r'brands', views.BrandViewSet, basename='brand')
router.register(r'categorys', views.CategoryViewSet, basename='category')
router.register(r'products', views.ProductViewSet, basename='product')
urlpatterns = [] + router.urls
